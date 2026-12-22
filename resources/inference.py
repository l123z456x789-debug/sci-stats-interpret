from itertools import combinations
import math
import numpy as np
from scipy import stats
from scipy.optimize import brentq
VERSION = '1.3.0'
BOOTSTRAP_SEED = 20261222
BOOTSTRAP_B = 400
def _json_num(x):
 if x is None:
  return None
 try:
  v = float(x)
  return v if math.isfinite(v) else None
 except Exception:
  return None
def _ci(est, se, alpha=0.05, clip=None, method='normal_approx'):
 if est is None or se is None or (not math.isfinite(float(se))) or (float(se) < 0):
  return {'estimate': _json_num(est), 'lower': None, 'upper': None, 'level': 1 - alpha, 'method': method, 'note': 'SE unavailable'}
 z = stats.norm.ppf(1 - alpha / 2)
 lo, hi = (float(est) - z * float(se), float(est) + z * float(se))
 if clip:
  lo, hi = (max(clip[0], lo), min(clip[1], hi))
 return {'estimate': _json_num(est), 'lower': _json_num(lo), 'upper': _json_num(hi), 'se': _json_num(se), 'level': 1 - alpha, 'method': method}
def shapiro(x):
 x = np.asarray(x, dtype=float)
 if len(x) < 3:
  return {'w': None, 'p': None, 'status': 'not_testable', 'note': 'n<3'}
 if len(np.unique(x)) == 1:
  return {'w': 1.0, 'p': 1.0, 'status': 'degenerate', 'note': 'zero variance'}
 if len(x) > 5000:
  return {'w': None, 'p': None, 'status': 'not_tested', 'note': 'n>5000; Shapiro–Wilk not used'}
 w, p = stats.shapiro(x)
 return {'w': _json_num(w), 'p': _json_num(p), 'status': 'tested'}
def describe(x, unit=None):
 x = np.asarray(x, dtype=float)
 x = x[np.isfinite(x)]
 n = len(x)
 out = {'n': n, 'unit': unit}
 if n == 0:
  out.update({'status': 'no_valid_observations'})
  return out
 q1, med, q3 = np.quantile(x, [0.25, 0.5, 0.75], method='linear')
 out.update({'mean': _json_num(np.mean(x)), 'median': _json_num(med), 'sd_sample': _json_num(np.std(x, ddof=1)) if n > 1 else None, 'q1': _json_num(q1), 'q3': _json_num(q3), 'iqr': _json_num(q3 - q1), 'min': _json_num(np.min(x)), 'max': _json_num(np.max(x)), 'skewness': _json_num(stats.skew(x, bias=False)) if n >= 3 and np.std(x) > 0 else None, 'normality_shapiro': shapiro(x)})
 if n > 1:
  sd = float(np.std(x, ddof=1))
  se = sd / math.sqrt(n)
  out['se_mean'] = _json_num(se)
  if sd == 0:
   out['mean_ci95'] = {'lower': out['mean'], 'upper': out['mean'], 'level': 0.95, 'method': 'degenerate_zero_variance'}
  else:
   tcrit = stats.t.ppf(0.975, n - 1)
   out['mean_ci95'] = {'lower': _json_num(out['mean'] - tcrit * se), 'upper': _json_num(out['mean'] + tcrit * se), 'level': 0.95, 'method': 'Student_t', 'df': n - 1}
 else:
  out['mean_ci95'] = {'lower': None, 'upper': None, 'level': 0.95, 'method': 'not_computable', 'note': 'n=1'}
 return out
def hedges_g(x, y):
 x, y = (np.asarray(x, float), np.asarray(y, float))
 nx, ny = (len(x), len(y))
 if nx < 2 or ny < 2:
  return {'name': 'Hedges_g', 'estimate': None, 'note': 'n<2'}
 sp2 = ((nx - 1) * np.var(x, ddof=1) + (ny - 1) * np.var(y, ddof=1)) / (nx + ny - 2)
 diff = float(np.mean(x) - np.mean(y))
 if sp2 <= 0:
  if diff == 0:
   return _ci(0.0, 0.0, method='degenerate_zero_pooled_variance') | {'name': 'Hedges_g', 'direction': 'x-y'}
  return {'name': 'Hedges_g', 'estimate': None, 'note': 'zero pooled variance with nonzero mean difference; standardized effect not finite'}
 df = nx + ny - 2
 d = diff / math.sqrt(sp2)
 J = 1.0 - 3.0 / (4.0 * df - 1.0) if df > 1 else 1.0
 g = J * d
 var_g = (nx + ny) / (nx * ny) + g * g / (2.0 * (nx + ny - 2))
 out = _ci(g, math.sqrt(var_g), method='Hedges_g_normal_approx')
 out.update({'name': 'Hedges_g', 'direction': 'positive_means_x_greater_than_y', 'small_sample_correction_J': J})
 return out
def _u_variance(x, y):
 nx, ny = (len(x), len(y))
 n = nx + ny
 _, counts = np.unique(np.concatenate([x, y]), return_counts=True)
 tie_term = float(np.sum(counts ** 3 - counts))
 var_u = nx * ny / 12.0 * (n + 1 - tie_term / (n * (n - 1))) if n > 1 else 0.0
 return var_u
def rank_biserial(x, y):
 x, y = (np.asarray(x, float), np.asarray(y, float))
 nx, ny = (len(x), len(y))
 if nx == 0 or ny == 0:
  return {'name': 'rank_biserial', 'estimate': None, 'note': 'empty group'}
 u = stats.mannwhitneyu(x, y, alternative='two-sided', method='auto').statistic
 rb = 2.0 * float(u) / (nx * ny) - 1.0
 var_u = _u_variance(x, y)
 se = 2.0 * math.sqrt(var_u) / (nx * ny) if var_u > 0 else 0.0
 out = _ci(rb, se, clip=(-1.0, 1.0), method='rank_biserial_U_normal_approx')
 out.update({'name': 'rank_biserial', 'u_x': _json_num(u), 'direction': 'positive_means_x_stochastically_greater_than_y'})
 return out
def mean_difference(x, y, equal_var=False):
 x, y = (np.asarray(x, float), np.asarray(y, float))
 nx, ny = (len(x), len(y))
 diff = float(np.mean(x) - np.mean(y))
 if nx < 2 or ny < 2:
  return {'estimate': diff, 'lower': None, 'upper': None, 'note': 'n<2'}
 if equal_var:
  df = nx + ny - 2
  sp2 = ((nx - 1) * np.var(x, ddof=1) + (ny - 1) * np.var(y, ddof=1)) / df
  se = math.sqrt(sp2 * (1 / nx + 1 / ny))
  method = 'Student_t_pooled'
 else:
  vx, vy = (float(np.var(x, ddof=1)), float(np.var(y, ddof=1)))
  se = math.sqrt(vx / nx + vy / ny)
  den = (vx / nx) ** 2 / (nx - 1) + (vy / ny) ** 2 / (ny - 1)
  df = (vx / nx + vy / ny) ** 2 / den if den > 0 else nx + ny - 2
  method = 'Welch_Satterthwaite'
 if se == 0:
  return {'estimate': diff, 'lower': diff, 'upper': diff, 'df': _json_num(df), 'level': 0.95, 'method': method + '_degenerate'}
 tcrit = stats.t.ppf(0.975, df)
 return {'estimate': _json_num(diff), 'lower': _json_num(diff - tcrit * se), 'upper': _json_num(diff + tcrit * se), 'se': _json_num(se), 'df': _json_num(df), 'level': 0.95, 'method': method, 'direction': 'x_mean_minus_y_mean'}
def two_independent(x, y, labels=('x', 'y'), alpha=0.05):
 x, y = (np.asarray(x, float), np.asarray(y, float))
 x, y = (x[np.isfinite(x)], y[np.isfinite(y)])
 if len(x) < 2 or len(y) < 2:
  return {'status': 'not_computable', 'reason': 'each group needs n>=2', 'descriptive': {labels[0]: describe(x), labels[1]: describe(y)}}
 sx, sy = (shapiro(x), shapiro(y))
 lev = None if np.var(x) == 0 and np.var(y) == 0 else stats.levene(x, y, center='median')
 normal_small_violation = min(len(x), len(y)) < 30 and any((s.get('p') is not None and s['p'] < alpha for s in (sx, sy)))
 out = {'design': 'independent_two_groups', 'labels': list(labels), 'descriptive': {labels[0]: describe(x), labels[1]: describe(y)}, 'assumptions': {'shapiro_x': sx, 'shapiro_y': sy, 'levene_median': {'w': _json_num(lev.statistic) if lev is not None else None, 'p': _json_num(lev.pvalue) if lev is not None else None, **({'note': 'zero within-group variance in both groups'} if lev is None else {})}}}
 if np.var(x) == 0 and np.var(y) == 0:
  same = float(np.mean(x)) == float(np.mean(y))
  out['primary_test'] = {'method': 'not_computable_zero_within_group_variance', 'p': None, 'note': 'both groups have zero within-group variance'}
  out['effect_size'] = {'name': 'Hedges_g', 'estimate': 0.0 if same else None, 'lower': 0.0 if same else None, 'upper': 0.0 if same else None, 'note': 'identical constant groups' if same else 'nonzero mean difference with zero pooled variance'}
  out['decision_rule'] = 'zero within-group variance in both groups; parametric/nonparametric population inference is not claimed'
  out['status'] = 'partial'
  out['alpha'] = alpha
  return out
 if normal_small_violation:
  mw = stats.mannwhitneyu(x, y, alternative='two-sided', method='auto')
  out['primary_test'] = {'method': 'Mann-Whitney U', 'statistic': _json_num(mw.statistic), 'p': _json_num(mw.pvalue), 'alternative': 'two-sided'}
  out['effect_size'] = rank_biserial(x, y)
  out['mean_difference_sensitivity'] = mean_difference(x, y, equal_var=False)
  out['decision_rule'] = 'small sample (min n<30) and Shapiro–Wilk violation -> Mann–Whitney U'
 else:
  equal_var = bool(lev.pvalue >= alpha and all((s.get('p') is not None and s['p'] >= alpha for s in (sx, sy))))
  tt = stats.ttest_ind(x, y, equal_var=equal_var)
  method = 'Student independent t' if equal_var else 'Welch independent t'
  out['primary_test'] = {'method': method, 'statistic_t': _json_num(tt.statistic), 'df': _json_num(tt.df), 'p': _json_num(tt.pvalue), 'alternative': 'two-sided'}
  out['effect_size'] = hedges_g(x, y)
  out['mean_difference'] = mean_difference(x, y, equal_var=equal_var)
  if any((s.get('p') is not None and s['p'] < alpha for s in (sx, sy))):
   mw = stats.mannwhitneyu(x, y, alternative='two-sided', method='auto')
   out['nonparametric_sensitivity'] = {'method': 'Mann-Whitney U', 'statistic': _json_num(mw.statistic), 'p': _json_num(mw.pvalue)}
  out['decision_rule'] = 'normality and Levene p>=alpha -> Student t; otherwise Welch t. For large samples mean-based inference uses Welch despite non-normality; Mann–Whitney sensitivity is reported when relevant.'
 out['alpha'] = alpha
 return out
def paired_test(x, y, labels=('before', 'after'), alpha=0.05):
 x, y = (np.asarray(x, float), np.asarray(y, float))
 ok = np.isfinite(x) & np.isfinite(y)
 x, y = (x[ok], y[ok])
 d = y - x
 n = len(d)
 if n < 2:
  return {'status': 'not_computable', 'reason': 'fewer than 2 complete pairs'}
 sd = shapiro(d)
 out = {'design': 'paired', 'labels': list(labels), 'n_pairs': n, 'descriptive': {labels[0]: describe(x), labels[1]: describe(y), 'difference_y_minus_x': describe(d)}, 'assumptions': {'shapiro_of_differences': sd}}
 if np.allclose(d, 0):
  out['primary_test'] = {'method': 'paired_degenerate_all_zero_differences', 'statistic_t': 0.0, 'df': n - 1, 'p': 1.0, 'note': 'all within-pair differences are exactly zero'}
  out['decision_rule'] = 'all differences zero; no variance to estimate, report the degenerate zero-difference result'
 elif n < 30 and sd.get('p') is not None and (sd['p'] < alpha):
  if np.allclose(d, 0):
   stat, p = (0.0, 1.0)
  else:
   w = stats.wilcoxon(d, alternative='two-sided', zero_method='wilcox')
   stat, p = (w.statistic, w.pvalue)
  out['primary_test'] = {'method': 'Wilcoxon signed-rank', 'statistic': _json_num(stat), 'p': _json_num(p)}
  out['decision_rule'] = 'small paired sample and non-normal differences -> Wilcoxon signed-rank'
 else:
  tt = stats.ttest_rel(y, x)
  out['primary_test'] = {'method': 'paired Student t', 'statistic_t': _json_num(tt.statistic), 'df': n - 1, 'p': _json_num(tt.pvalue)}
  out['decision_rule'] = 'paired t on within-pair differences; Wilcoxon used only for small non-normal differences'
 se = float(np.std(d, ddof=1) / math.sqrt(n))
 tcrit = stats.t.ppf(0.975, n - 1)
 md = float(np.mean(d))
 out['mean_difference'] = {'estimate': md, 'lower': md - tcrit * se, 'upper': md + tcrit * se, 'se': se, 'df': n - 1, 'level': 0.95, 'direction': 'y_minus_x_within_pair', 'method': 'paired_Student_t'}
 if np.std(d, ddof=1) > 0:
  dz = md / float(np.std(d, ddof=1))
  out['effect_size'] = _ci(dz, math.sqrt(1 / n + dz * dz / (2 * n)), method='Cohen_dz_normal_approx')
  out['effect_size'].update({'name': 'Cohen_dz', 'direction': 'positive_means_y_greater_than_x'})
 elif md == 0:
  out['effect_size'] = _ci(0.0, 0.0, method='Cohen_dz_degenerate_zero_difference')
  out['effect_size'].update({'name': 'Cohen_dz', 'direction': 'positive_means_y_greater_than_x', 'note': 'all differences zero'})
 else:
  out['effect_size'] = {'name': 'Cohen_dz', 'estimate': None, 'note': 'zero SD of differences'}
 out['alpha'] = alpha
 return out
def _eta_from_nc(nc, N):
 return float(nc / (nc + N))
def eta_squared_anova(groups):
 k = len(groups)
 N = sum((len(g) for g in groups))
 allv = np.concatenate(groups)
 grand = float(np.mean(allv))
 ssb = sum((len(g) * (float(np.mean(g)) - grand) ** 2 for g in groups))
 ssw = sum((float(np.sum((g - np.mean(g)) ** 2)) for g in groups))
 sst = ssb + ssw
 eta = ssb / sst if sst > 0 else None
 msw = ssw / (N - k) if N > k else None
 omega = (ssb - (k - 1) * msw) / (sst + msw) if msw is not None and sst + msw > 0 else None
 out = {'name': 'eta_squared', 'estimate': _json_num(eta), 'omega_squared': _json_num(omega), 'method': 'noncentral_F_inversion'}
 if eta is None or N <= k or ssw <= 0:
  out.update({'lower': None, 'upper': None, 'note': 'not computable'})
  return out
 F = ssb / (k - 1) / msw
 df1, df2 = (k - 1, N - k)
 def solve_nc(target):
  f0 = stats.ncf.cdf(F, df1, df2, 0.0)
  if f0 < target:
   return 0.0
  hi = max(1.0, F * df1)
  for _ in range(60):
   if stats.ncf.cdf(F, df1, df2, hi) < target:
    break
   hi *= 2
  try:
   return brentq(lambda nc: stats.ncf.cdf(F, df1, df2, nc) - target, 0.0, hi, maxiter=200)
  except Exception:
   return None
 lo_nc = solve_nc(0.95)
 hi_nc = solve_nc(0.05)
 out['lower'] = _json_num(_eta_from_nc(lo_nc, N)) if lo_nc is not None else None
 out['upper'] = _json_num(_eta_from_nc(hi_nc, N)) if hi_nc is not None else None
 out['level'] = 0.95
 out['f_observed'] = _json_num(F)
 return out
def welch_anova(groups):
 k = len(groups)
 if any((len(g) < 2 or np.var(g, ddof=1) <= 0 for g in groups)):
  return None
 ns = np.array([len(g) for g in groups], float)
 means = np.array([np.mean(g) for g in groups], float)
 vars_ = np.array([np.var(g, ddof=1) for g in groups], float)
 w = ns / vars_
 W = float(np.sum(w))
 xw = float(np.sum(w * means) / W)
 A = float(np.sum(w * (means - xw) ** 2) / (k - 1))
 B = float(np.sum((1 - w / W) ** 2 / (ns - 1)))
 denom = 1 + 2 * (k - 2) / (k * k - 1) * B
 F = A / denom if denom > 0 else None
 df2 = (k * k - 1) / (3 * B) if B > 0 else None
 p = stats.f.sf(F, k - 1, df2) if F is not None and df2 else None
 return {'f': _json_num(F), 'df1': k - 1, 'df2': _json_num(df2), 'p': _json_num(p)}
def _kw_stat(groups):
 allv = np.concatenate(groups)
 N = len(allv)
 ranks = stats.rankdata(allv)
 idx = 0
 rank_sums = []
 for g in groups:
  rank_sums.append(float(np.sum(ranks[idx:idx + len(g)])))
  idx += len(g)
 H = 12.0 / (N * (N + 1)) * sum((rs * rs / len(g) for rs, g in zip(rank_sums, groups))) - 3 * (N + 1)
 _, counts = np.unique(allv, return_counts=True)
 tie = 1 - float(np.sum(counts ** 3 - counts)) / (N ** 3 - N) if N > 1 else 1.0
 if tie > 0:
  H /= tie
 return H
def epsilon_squared_kw(groups, observed_h, B=BOOTSTRAP_B):
 k = len(groups)
 N = sum((len(g) for g in groups))
 est = max(0.0, (observed_h - k + 1) / (N - k)) if N > k else None
 if est is None:
  return {'name': 'epsilon_squared', 'estimate': None}
 rng = np.random.default_rng(BOOTSTRAP_SEED)
 boot = []
 for _ in range(B):
  bg = [rng.choice(g, size=len(g), replace=True) for g in groups]
  try:
   h = _kw_stat(bg)
   boot.append(max(0.0, (h - k + 1) / (N - k)))
  except Exception:
   pass
 lo, hi = np.quantile(boot, [0.025, 0.975]) if len(boot) >= 20 else (None, None)
 return {'name': 'epsilon_squared', 'estimate': _json_num(est), 'lower': _json_num(lo), 'upper': _json_num(hi), 'level': 0.95, 'method': 'percentile_group_bootstrap', 'bootstrap_B': len(boot), 'bootstrap_seed': BOOTSTRAP_SEED, 'negative_values_truncated_to_zero': True}
def holm(pvalues):
 valid = [(float(p), i) for i, p in enumerate(pvalues) if p is not None and math.isfinite(float(p))]
 out = [None] * len(pvalues)
 running = 0.0
 m = len(valid)
 for rank, (p, i) in enumerate(sorted(valid)):
  running = max(running, min(1.0, p * (m - rank)))
  out[i] = running
 return out
def dunn_posthoc(groups, labels, alpha=0.05):
 allv = np.concatenate(groups)
 N = len(allv)
 ranks = stats.rankdata(allv)
 _, counts = np.unique(allv, return_counts=True)
 tie_term = 1 - float(np.sum(counts ** 3 - counts)) / (N * (N * N - 1)) if N > 1 else 1.0
 mean_ranks = {}
 idx = 0
 for lab, g in zip(labels, groups):
  mean_ranks[lab] = float(np.mean(ranks[idx:idx + len(g)]))
  idx += len(g)
 raw = []
 for i, j in combinations(range(len(groups)), 2):
  ga, gb = (groups[i], groups[j])
  se = math.sqrt(N * (N + 1) / 12.0 * tie_term * (1 / len(ga) + 1 / len(gb)))
  z = (mean_ranks[labels[i]] - mean_ranks[labels[j]]) / se if se > 0 else 0.0
  p = 2 * stats.norm.sf(abs(z))
  raw.append({'pair': [labels[i], labels[j]], 'z': _json_num(z), 'p_uncorrected': _json_num(p), 'groups': (i, j)})
 adjusted = holm([r['p_uncorrected'] for r in raw])
 out = []
 for r, adj in zip(raw, adjusted):
  i, j = r.pop('groups')
  r['p_holm'] = adj
  r['reject_0.05'] = bool(adj < alpha)
  r['rank_biserial_first_minus_second'] = rank_biserial(groups[i], groups[j])
  out.append(r)
 return out
def tukey_posthoc(groups, labels):
 res = stats.tukey_hsd(*groups)
 ci = res.confidence_interval(confidence_level=0.95)
 out = []
 for i, j in combinations(range(len(groups)), 2):
  out.append({'pair': [labels[i], labels[j]], 'mean_difference_first_minus_second': _json_num(res.statistic[i, j]), 'ci95': {'lower': _json_num(ci.low[i, j]), 'upper': _json_num(ci.high[i, j]), 'method': 'Tukey_HSD'}, 'p': _json_num(res.pvalue[i, j]), 'hedges_g_first_minus_second': hedges_g(groups[i], groups[j])})
 return out
def games_howell_posthoc(groups, labels):
 k = len(groups)
 out = []
 for i, j in combinations(range(k), 2):
  a, b = (groups[i], groups[j])
  diff = float(np.mean(a) - np.mean(b))
  va, vb = (float(np.var(a, ddof=1)), float(np.var(b, ddof=1)))
  se = math.sqrt(0.5 * (va / len(a) + vb / len(b)))
  df = (va / len(a) + vb / len(b)) ** 2 / ((va / len(a)) ** 2 / (len(a) - 1) + (vb / len(b)) ** 2 / (len(b) - 1))
  q = abs(diff) / se if se > 0 else 0.0
  p = float(stats.studentized_range.sf(q, k, df))
  qc = float(stats.studentized_range.ppf(0.95, k, df))
  out.append({'pair': [labels[i], labels[j]], 'mean_difference_first_minus_second': diff, 'ci95': {'lower': diff - qc * se, 'upper': diff + qc * se, 'method': 'Games-Howell_studentized_range'}, 'p': p, 'df': _json_num(df), 'q': _json_num(q), 'hedges_g_first_minus_second': hedges_g(a, b)})
 return out
def multi_independent(groups, labels, alpha=0.05):
 groups = [np.asarray(g, float)[np.isfinite(g)] for g in groups]
 if len(groups) < 2 or any((len(g) < 2 for g in groups)):
  return {'status': 'not_computable', 'reason': 'need >=2 groups with n>=2'}
 k = len(groups)
 sh = [shapiro(g) for g in groups]
 identical = len(np.unique(np.concatenate(groups))) == 1
 lev = None if identical else stats.levene(*groups, center='median')
 normal_ok = all((s.get('p') is not None and s['p'] >= alpha for s in sh))
 min_n = min((len(g) for g in groups))
 small_non_normal = min_n < 30 and (not normal_ok)
 out = {'design': 'independent_multi_groups', 'labels': list(labels), 'descriptive': {lab: describe(g) for lab, g in zip(labels, groups)}, 'assumptions': {'shapiro_by_group': dict(zip(labels, sh)), 'levene_median': {'w': _json_num(lev.statistic) if lev is not None else None, 'p': _json_num(lev.pvalue) if lev is not None else None, **({'note': 'zero total variance'} if identical else {})}}}
 if identical:
  out['primary_test'] = {'method': 'not_computable_all_observations_identical', 'p': None, 'note': 'all observations are identical across groups'}
  out['effect_size'] = {'name': 'eta_squared', 'estimate': None, 'lower': None, 'upper': None, 'note': 'zero total variance'}
  out['decision_rule'] = 'zero total variance; no omnibus hypothesis test is computable'
  out['status'] = 'partial'
  out['alpha'] = alpha
  return out
 if small_non_normal:
  kw = stats.kruskal(*groups)
  out['primary_test'] = {'method': 'Kruskal-Wallis', 'statistic_h': _json_num(kw.statistic), 'df': k - 1, 'p': _json_num(kw.pvalue)}
  out['effect_size'] = epsilon_squared_kw(groups, kw.statistic)
  out['posthoc'] = {'method': 'Dunn_with_Holm', 'comparisons': dunn_posthoc(groups, labels, alpha)}
  out['decision_rule'] = 'min group n<30 and at least one Shapiro–Wilk p<alpha -> Kruskal–Wallis'
 else:
  if lev.pvalue >= alpha:
   aov = stats.f_oneway(*groups)
   out['primary_test'] = {'method': 'one-way ANOVA', 'statistic_f': _json_num(aov.statistic), 'df1': k - 1, 'df2': sum((len(g) for g in groups)) - k, 'p': _json_num(aov.pvalue)}
   out['posthoc'] = {'method': 'Tukey_HSD_familywise', 'comparisons': tukey_posthoc(groups, labels)}
   out['decision_rule'] = 'group normality not contradicted and Levene p>=alpha (or large-sample robustness) -> classical ANOVA'
  else:
   wa = welch_anova(groups)
   if wa is None:
    kw = stats.kruskal(*groups)
    out['primary_test'] = {'method': 'Kruskal-Wallis', 'statistic_h': _json_num(kw.statistic), 'df': k - 1, 'p': _json_num(kw.pvalue), 'note': 'Welch ANOVA not computable because of zero within-group variance'}
    out['effect_size'] = epsilon_squared_kw(groups, kw.statistic)
    out['posthoc'] = {'method': 'Dunn_with_Holm', 'comparisons': dunn_posthoc(groups, labels, alpha)}
   else:
    out['primary_test'] = {'method': 'Welch ANOVA', **wa}
    out['posthoc'] = {'method': 'Games-Howell_familywise', 'comparisons': games_howell_posthoc(groups, labels)}
   out['decision_rule'] = 'Levene p<alpha -> Welch ANOVA + Games–Howell (unless degenerate)'
  out['effect_size'] = eta_squared_anova(groups)
  if out['primary_test'].get('method') == 'Welch ANOVA':
   out['effect_size']['note'] = 'eta^2/omega^2 and noncentral-F CI use classical one-way SS decomposition; Welch test statistic is reported separately'
  if not normal_ok:
   kw = stats.kruskal(*groups)
   out['nonparametric_sensitivity'] = {'method': 'Kruskal-Wallis', 'statistic_h': _json_num(kw.statistic), 'p': _json_num(kw.pvalue)}
 out['alpha'] = alpha
 return out
def correlation(x, y, alpha=0.05):
 x, y = (np.asarray(x, float), np.asarray(y, float))
 ok = np.isfinite(x) & np.isfinite(y)
 x, y = (x[ok], y[ok])
 n = len(x)
 if n < 4 or np.std(x) == 0 or np.std(y) == 0:
  return {'status': 'not_computable', 'reason': 'n<4 or zero variance', 'n': n}
 pr = stats.pearsonr(x, y)
 sr = stats.spearmanr(x, y)
 def fisher(r, method):
  if abs(r) >= 1:
   return {'estimate': _json_num(r), 'lower': _json_num(r), 'upper': _json_num(r), 'level': 0.95, 'method': method + '_degenerate'}
  z = np.arctanh(r)
  se = 1 / math.sqrt(n - 3)
  zc = stats.norm.ppf(0.975)
  return {'estimate': _json_num(r), 'lower': _json_num(np.tanh(z - zc * se)), 'upper': _json_num(np.tanh(z + zc * se)), 'level': 0.95, 'se_fisher_z': se, 'method': method}
 sx, sy = (shapiro(x), shapiro(y))
 primary = 'Pearson' if all((s.get('p') is not None and s['p'] >= alpha for s in (sx, sy))) else 'Spearman'
 return {'n': n, 'primary': primary, 'decision_rule': 'both Shapiro–Wilk p>=alpha -> Pearson primary; otherwise Spearman primary; both are reported', 'pearson': {'r': _json_num(pr.statistic), 'p': _json_num(pr.pvalue), 'r_squared': _json_num(pr.statistic ** 2), 'ci95': fisher(pr.statistic, 'Fisher_z')}, 'spearman': {'rho': _json_num(sr.statistic), 'p': _json_num(sr.pvalue), 'ci95': fisher(sr.statistic, 'Fisher_z_approx')}, 'assumptions': {'shapiro_x': sx, 'shapiro_y': sy}, 'interpretation_limit': 'association only; no causal inference'}
def simple_ols(x, y):
 x, y = (np.asarray(x, float), np.asarray(y, float))
 ok = np.isfinite(x) & np.isfinite(y)
 x, y = (x[ok], y[ok])
 n = len(x)
 if n < 3 or np.std(x) == 0:
  return {'status': 'not_computable', 'reason': 'n<3 or zero predictor variance'}
 X = np.column_stack([np.ones(n), x])
 beta, *_ = np.linalg.lstsq(X, y, rcond=None)
 resid = y - X @ beta
 df = n - 2
 sse = float(resid @ resid)
 mse = sse / df
 xtx_inv = np.linalg.pinv(X.T @ X)
 se = np.sqrt(np.diag(xtx_inv) * mse)
 tvals = beta / se
 pvals = 2 * stats.t.sf(np.abs(tvals), df)
 tcrit = stats.t.ppf(0.975, df)
 sst = float(np.sum((y - np.mean(y)) ** 2))
 r2 = 1 - sse / sst if sst > 0 else None
 return {'n': n, 'df_resid': df, 'intercept': _coef('intercept', beta[0], se[0], tvals[0], pvals[0], tcrit), 'slope': _coef('slope', beta[1], se[1], tvals[1], pvals[1], tcrit), 'r_squared': _json_num(r2), 'residual_normality_shapiro': shapiro(resid), 'method': 'OLS_simple_linear', 'interpretation_limit': 'associational unless design supports causality'}
def multivariate_ols(X, y, names):
 X, y = (np.asarray(X, float), np.asarray(y, float))
 names = list(names)
 ok = np.isfinite(y) & np.all(np.isfinite(X), axis=1)
 X, y = (X[ok], y[ok])
 n, q = X.shape
 p = q + 1
 if n <= p or q < 1:
  return {'status': 'not_computable', 'reason': 'n<=predictors+1'}
 A = np.column_stack([np.ones(n), X])
 beta, *_ = np.linalg.lstsq(A, y, rcond=None)
 resid = y - A @ beta
 df = n - p
 sse = float(resid @ resid)
 mse = sse / df
 cov = np.linalg.pinv(A.T @ A) * mse
 se = np.sqrt(np.maximum(np.diag(cov), 0))
 tcrit = stats.t.ppf(0.975, df)
 coeffs = []
 for i, name in enumerate(['intercept'] + names):
  tv = beta[i] / se[i] if se[i] > 0 else None
  pv = 2 * stats.t.sf(abs(tv), df) if tv is not None else None
  coeffs.append(_coef(name, beta[i], se[i], tv, pv, tcrit))
 sst = float(np.sum((y - np.mean(y)) ** 2))
 r2 = 1 - sse / sst if sst > 0 else None
 adj = 1 - (1 - r2) * (n - 1) / df if r2 is not None else None
 vifs = {}
 for j, name in enumerate(names):
  others = np.delete(X, j, axis=1)
  if others.shape[1] == 0:
   vifs[name] = 1.0
   continue
  Z = np.column_stack([np.ones(n), others])
  b, *_ = np.linalg.lstsq(Z, X[:, j], rcond=None)
  rr = X[:, j] - Z @ b
  ss = float(rr @ rr)
  tt = float(np.sum((X[:, j] - np.mean(X[:, j])) ** 2))
  rj = 1 - ss / tt if tt > 0 else 1.0
  vifs[name] = _json_num(1 / (1 - rj)) if rj < 1 else None
 padj = holm([c['p'] for c in coeffs if c['name'] != 'intercept'])
 for c, ph in zip([c for c in coeffs if c['name'] != 'intercept'], padj):
  c['p_holm_across_predictors'] = ph
 return {'n': n, 'df_resid': df, 'coefficients': coeffs, 'r_squared': _json_num(r2), 'adjusted_r_squared': _json_num(adj), 'residual_normality_shapiro': shapiro(resid), 'vif': vifs, 'method': 'OLS_multivariate', 'interpretation_limit': 'associational; check residual and multicollinearity diagnostics'}
def _coef(name, est, se, t, p, tcrit):
 est, se = (_json_num(est), _json_num(se))
 return {'name': name, 'estimate': est, 'se': se, 't': _json_num(t), 'p': _json_num(p), 'ci95': {'lower': _json_num(est - tcrit * se) if est is not None and se is not None else None, 'upper': _json_num(est + tcrit * se) if est is not None and se is not None else None, 'level': 0.95, 'method': 'Student_t'}}
