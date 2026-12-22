import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inference as INF
VERSION = '1.3.0'
try:
 import matplotlib
 matplotlib.use('Agg')
 import matplotlib.pyplot as plt
 HAS_MPL = True
except Exception:
 plt = None
 HAS_MPL = False
import scipy
ALIASES = {'case_id': ['case_id', 'caseId', 'id'], 'output_contract': ['output_contract', 'outputContract', 'contract', 'outputs'], 'dictionary': ['dictionary', 'data_dictionary', 'dict', 'fields', 'schema'], 'rules': ['rules', 'unit_rules', 'qc_rules', 'metric_rules', 'analysis_rules'], 'workorder': ['workorder', 'work_order', 'steps', 'analysis_steps', 'tasks', 'instructions'], 'group_field': ['group_field', 'group_by', 'class_field', 'target_class'], 'target_field': ['target_field', 'target', 'outcome', 'response', 'dependent_variable']}
MISSING = {'', 'na', 'n/a', 'n.a.', 'null', 'none', 'nil', '-', '--', '—', '..', '#n/a', 'nan', '-999', '-9999', '-999.0', '-9999.0', 'missing', '缺失', '?'}
ND = {'nd', 'n.d.', 'not detected', '未检出', '未检测'}
LOD = {'blq', 'bql', 'below lod', 'below loq', '低于检出限', '低于定量限', '<lod', '<loq'}
NUMERIC_TYPES = {'numeric', 'number', 'float', 'int', 'integer', 'continuous', 'real', '数值'}
GROUP_TYPES = {'group', 'categorical', 'category', 'factor', 'class', 'label', '分组', '类别'}
GROUP_NAMES = {'group', 'group_id', 'class', 'class_id', 'target', 'target_class', 'species', 'cultivar', 'category', 'label', 'type', 'iris_class', 'wine_class'}
TARGET_HINTS = ('strength', 'outcome', 'response', 'dependent', 'target')
SUPPORTED_EXT = ('.csv', '.tsv', '.txt', '.db', '.sqlite', '.sqlite3')
def find_key(obj, aliases):
 if not isinstance(obj, dict):
  return None
 for a in aliases:
  if a in obj:
   return obj[a]
 for a in aliases:
  for k in obj:
   if str(k).lower().replace('-', '_') == a:
    return obj[k]
 return None
@lru_cache(maxsize=50000)
def norm_text(v):
 s = unicodedata.normalize('NFKC', str('' if v is None else v))
 s = s.strip().strip('"\'').lower()
 s = re.sub('\\s+', ' ', s)
 return s.replace('\xa0', ' ').replace('\u200b', '').replace('\u3000', ' ')
@lru_cache(maxsize=50000)
def parse_number(v):
 s = unicodedata.normalize('NFKC', str('' if v is None else v)).strip()
 if not s:
  return None
 low = s.lower()
 if low in MISSING or low in ND or low in LOD:
  return None
 if re.match('^\\d{4}[-/]\\d{1,2}[-/]\\d{1,2}(?:[T\\s].*)?$', s) or re.match('^\\d{1,2}:\\d{2}(?::\\d{2})?$', s):
  return None
 if low.startswith('<'):
  return None
 neg = s.startswith('(') and s.endswith(')')
 if neg:
  s = s[1:-1]
 if ',' in s and (not re.fullmatch('[+-]?\\d{1,3}(?:,\\d{3})+(?:\\.\\d*)?(?:[eE][+-]?\\d+)?%?', s)):
  return None
 s = s.replace(',', '').replace('%', '').strip()
 m = re.fullmatch('[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)(?:[eE][+-]?\\d+)?', s)
 if not m:
  return None
 try:
  out = float(s)
  return -out if neg else out
 except Exception:
  return None
@lru_cache(maxsize=50000)
def classify(v):
 s = unicodedata.normalize('NFKC', str('' if v is None else v)).strip()
 low = s.lower()
 if low in MISSING:
  return 'entry_missing'
 if low in ND:
  return 'not_detected'
 if low in LOD or re.match('^<\\s*\\d', s):
  return 'below_lod'
 if low in {'0', '0.0', '0.00'}:
  return 'true_zero'
 if parse_number(s) is not None:
  return 'valid'
 return 'invalid'
def read_text(path):
 data = open(path, 'rb').read()
 best, best_enc, best_score = (None, None, None)
 for enc in ('utf-8-sig', 'utf-8', 'gb18030', 'big5', 'latin-1'):
  try:
   text = data.decode(enc)
  except Exception:
   continue
  score = text.count('�') * 100 + sum((text.count(c) for c in ('Ã', 'Â', 'â', 'ï')))
  if best is None or score < best_score:
   best, best_enc, best_score = (text, enc, score)
  if score == 0 and enc != 'latin-1':
   break
 return (best, best_enc)
def sniff_delim(text):
 counts = {'\t': 0, ';': 0, ',': 0}
 for line in text.splitlines()[:30]:
  if not line.strip():
   continue
  quoted = False
  for c in line:
   if c == '"':
    quoted = not quoted
   elif c in counts and (not quoted):
    counts[c] += 1
 if counts['\t'] > 0:
  return '\t'
 return ';' if counts[';'] > counts[','] else ','
def load_delimited(path):
 text, enc = read_text(path)
 delim = sniff_delim(text)
 reader = csv.DictReader(text.splitlines(), delimiter=delim)
 if not reader.fieldnames:
  return ([], [], {'encoding': enc, 'delimiter': repr(delim), 'status': 'header_missing'})
 cols = [str(c).strip() for c in reader.fieldnames]
 rows = []
 for i, row in enumerate(reader, 2):
  r = {str(k).strip(): '' if v is None else str(v) for k, v in row.items() if k is not None}
  r['_src_row'] = str(i)
  rows.append(r)
 return (rows, cols, {'encoding': enc, 'delimiter': repr(delim)})
def load_sqlite(path):
 uri = 'file:' + os.path.abspath(path).replace('\\', '/') + '?mode=ro'
 conn = sqlite3.connect(uri, uri=True)
 cur = conn.cursor()
 names = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
 out = []
 for name in names:
  try:
   quoted = name.replace('"', '""')
   schema = [{'name': r[1], 'declared_type': r[2], 'not_null': bool(r[3]), 'primary_key': bool(r[5])} for r in cur.execute('PRAGMA table_info("%s")' % quoted)]
   query = 'SELECT * FROM "%s"' % quoted
   cur.execute(query)
   cols = [d[0] for d in cur.description]
   rows = []
   for i, vals in enumerate(cur.fetchall(), 1):
    r = {c: '' if v is None else str(v) for c, v in zip(cols, vals)}
    r['_src_row'] = '%s#%d' % (name, i)
    rows.append(r)
   out.append({'id': '%s:%s' % (os.path.basename(path), name), 'source': path, 'table': name, 'rows': rows, 'columns': cols, 'load_meta': {'engine': 'sqlite3', 'table': name, 'query': query, 'schema': schema}})
  except sqlite3.Error as e:
   out.append({'id': '%s:%s' % (os.path.basename(path), name), 'source': path, 'table': name, 'rows': [], 'columns': [], 'load_meta': {'error': str(e)}})
 conn.close()
 return out
def _is_under(path, parent):
 try:
  return os.path.commonpath([os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(parent))]) == os.path.normcase(os.path.abspath(parent))
 except Exception:
  return False
def collect_paths(case, root, exclude_dirs=None):
 paths = set()
 exclude_dirs = [os.path.abspath(p) for p in exclude_dirs or []]
 def walk(x):
  if isinstance(x, dict):
   for v in x.values():
    walk(v)
  elif isinstance(x, list):
   for v in x:
    walk(v)
  elif isinstance(x, str):
   if x.lower().endswith(SUPPORTED_EXT):
    paths.add(x)
 walk(case)
 for base, dirs, files in os.walk(root):
  dirs[:] = [d for d in dirs if not d.startswith('.') and d not in {'output', 'work', '__pycache__'} and (not any((_is_under(os.path.join(base, d), ex) for ex in exclude_dirs))) and (not (os.path.isfile(os.path.join(base, d, 'result.json')) and os.path.isfile(os.path.join(base, d, 'results.json'))))]
  if any((_is_under(base, ex) for ex in exclude_dirs)):
   continue
  for f in files:
   if f.lower().endswith(SUPPORTED_EXT):
    paths.add(os.path.join(base, f))
 resolved = []
 for p in sorted(paths):
  cand = p if os.path.isabs(p) else os.path.join(root, p)
  if os.path.isfile(cand):
   resolved.append(os.path.abspath(cand))
  elif os.path.isfile(os.path.join(root, os.path.basename(p))):
   resolved.append(os.path.abspath(os.path.join(root, os.path.basename(p))))
 resolved = [p for p in resolved if not any((_is_under(p, ex) for ex in exclude_dirs))]
 return sorted(set(resolved))
def iter_fields(dictionary):
 if isinstance(dictionary, dict):
  if isinstance(dictionary.get('fields'), list):
   yield from dictionary['fields']
  else:
   for name, spec in dictionary.items():
    if isinstance(spec, dict):
     spec = dict(spec)
     spec.setdefault('name', name)
     yield spec
 elif isinstance(dictionary, list):
  yield from dictionary
def field_specs(case, root=None):
 specs, aliases, metadata_paths, errors = ({}, {}, [], [])
 def add(fd):
  if not isinstance(fd, dict):
   return
  name = fd.get('name') or fd.get('field') or fd.get('column')
  if not name:
   return
  fd = dict(fd)
  for key in ('is_group', 'is_target'):
   if isinstance(fd.get(key), str):
    fd[key] = fd[key].strip().lower() in {'1', 'true', 'yes', 'y'}
  if isinstance(fd.get('aliases'), str):
   fd['aliases'] = [x.strip() for x in re.split('[|;]', fd['aliases']) if x.strip()]
  specs[str(name)] = fd
  for a in fd.get('aliases') or []:
   aliases[str(a)] = str(name)
 dictionary = find_key(case, ALIASES['dictionary']) or {}
 if isinstance(dictionary, (dict, list)):
  for fd in iter_fields(dictionary):
   add(fd)
 if root:
  candidates = []
  if isinstance(dictionary, str):
   candidates.append(dictionary)
  for base, dirs, files in os.walk(root):
   dirs[:] = [d for d in dirs if not d.startswith('.') and d not in {'output', 'work', '__pycache__'}]
   for f in files:
    low = f.lower()
    if low.endswith(('.json', '.csv', '.tsv', '.txt')) and any((k in low for k in ('dictionary', 'data_dict', 'schema', 'fields'))):
     candidates.append(os.path.join(base, f))
  for p in sorted(set(candidates)):
   path = p if os.path.isabs(p) else os.path.join(root, p)
   if not os.path.isfile(path):
    continue
   path = os.path.abspath(path)
   metadata_paths.append(path)
   try:
    if path.lower().endswith('.json'):
     obj = json.load(open(path, 'r', encoding='utf-8-sig'))
     fields = iter_fields(find_key(obj, ALIASES['dictionary']) or obj)
    else:
     rows, _, _ = load_delimited(path)
     fields = rows
    for fd in fields:
     add(fd)
   except Exception as exc:
    errors.append('dictionary_load_error=%s:%s' % (path, exc))
 return (specs, aliases, sorted(set(metadata_paths)), errors)
def align_rows(rows, aliases):
 log = []
 for r in rows:
  for a, canonical in aliases.items():
   if a in r and canonical not in r:
    r[canonical] = r.pop(a)
    log.append({'row': r.get('_src_row'), 'from': a, 'to': canonical})
 return log
def infer_numeric(rows, specs):
 cols = [c for c in (rows[0] if rows else {}) if not c.startswith('_')]
 numeric = set()
 for c in cols:
  typ = str((specs.get(c) or {}).get('type', '')).lower()
  fd = specs.get(c) or {}
  if typ in GROUP_TYPES or fd.get('is_group') or str(fd.get('role', '')).lower() == 'group':
   continue
  if typ in NUMERIC_TYPES:
   numeric.add(c)
   continue
  vals = [r.get(c, '') for r in rows if str(r.get(c, '')).strip()]
  if not vals:
   continue
  valid = sum((classify(v) in {'valid', 'true_zero'} for v in vals))
  if valid / len(vals) >= 0.9:
   numeric.add(c)
 return numeric
def choose_group(rows, numeric, specs, case):
 explicit = find_key(case, ALIASES['group_field'])
 if isinstance(explicit, list):
  explicit = explicit[0] if explicit else None
 candidates = []
 if explicit:
  candidates.append(str(explicit))
 for c, fd in specs.items():
  if fd.get('is_group') or str(fd.get('type', '')).lower() in GROUP_TYPES or str(fd.get('role', '')).lower() == 'group':
   candidates.append(c)
 for c in rows[0] if rows else {}:
  if c.startswith('_'):
   continue
  if c.lower() in GROUP_NAMES:
   candidates.append(c)
 for c in rows[0] if rows else {}:
  if c.startswith('_') or c in candidates:
   continue
  vals = [norm_text(r.get(c)) for r in rows if norm_text(r.get(c))]
  uniq = sorted(set(vals))
  if 2 <= len(uniq) <= 10 and len(rows) / len(uniq) >= 10:
   if c not in numeric or any((h in c.lower() for h in ('class', 'species', 'cultivar', 'group', 'label', 'type', 'target'))):
    candidates.append(c)
 for c in candidates:
  if c not in (rows[0] if rows else {}):
   continue
  vals = [norm_text(r.get(c)) for r in rows if norm_text(r.get(c))]
  if 2 <= len(set(vals)) <= 20:
   return c
 return None
def choose_target(rows, numeric, specs, case):
 explicit = find_key(case, ALIASES['target_field'])
 if isinstance(explicit, list):
  explicit = explicit[0] if explicit else None
 if explicit and str(explicit) in numeric:
  return str(explicit)
 for c, fd in specs.items():
  if c in numeric and (fd.get('is_target') or str(fd.get('role', '')).lower() in {'target', 'outcome', 'response'}):
   return c
 for c in numeric:
  if any((h in c.lower() for h in TARGET_HINTS)):
   return c
 return None
def clean_table(table, specs, aliases, rules):
 rows = [dict(r) for r in table['rows']]
 alignment = align_rows(rows, aliases)
 numeric = infer_numeric(rows, specs)
 key_fields = []
 for c, fd in specs.items():
  if fd.get('is_key') or fd.get('primary_key') or fd.get('key'):
   key_fields.append(c)
 if isinstance(rules, dict):
  dd = rules.get('dedup') or {}
  if isinstance(dd.get('keys'), list):
   key_fields = [str(k) for k in dd['keys']]
 classified = {}
 for i, r in enumerate(rows):
  for c in r:
   if not c.startswith('_'):
    state = classify(r[c])
    if state == 'invalid' and c not in numeric:
     state = 'valid_text'
    classified[i, c] = state
 removed = []
 keep = list(range(len(rows)))
 seen, exact_drop = ({}, set())
 for i in keep:
  fingerprint = tuple(((c, norm_text(rows[i].get(c))) for c in sorted(rows[i]) if not c.startswith('_')))
  if fingerprint in seen:
   exact_drop.add(i)
   removed.append({'record_id': rows[i].get('_src_row'), 'reason': 'exact_duplicate', 'kept_record_id': rows[seen[fingerprint]].get('_src_row')})
  else:
   seen[fingerprint] = i
 keep = [i for i in keep if i not in exact_drop]
 key_drop = set()
 dup_details = []
 if key_fields:
  groups = defaultdict(list)
  for i in keep:
   key = tuple((norm_text(rows[i].get(k)) for k in key_fields))
   if any(key):
    groups[key].append(i)
  for key, idxs in groups.items():
   if len(idxs) < 2:
    continue
   def completeness(i):
    return sum((classified.get((i, c)) in {'valid', 'true_zero'} for c in rows[i] if not c.startswith('_')))
   best_score = max((completeness(i) for i in idxs))
   kept = next((i for i in idxs if completeness(i) == best_score))
   dropped = [i for i in idxs if i != kept]
   key_drop.update(dropped)
   dup_details.append({'key': dict(zip(key_fields, key)), 'kept': rows[kept].get('_src_row'), 'removed': [rows[i].get('_src_row') for i in dropped], 'rule': 'most_complete_then_first'})
   for i in dropped:
    removed.append({'record_id': rows[i].get('_src_row'), 'reason': 'key_duplicate', 'kept_record_id': rows[kept].get('_src_row'), 'key': dict(zip(key_fields, key))})
 keep = [i for i in keep if i not in key_drop]
 anomalies = []
 bounds = rules.get('bounds', {}) if isinstance(rules, dict) else {}
 for c in sorted(numeric):
  vals, idxs = ([], [])
  for i in keep:
   if classified.get((i, c)) in {'valid', 'true_zero'}:
    v = parse_number(rows[i].get(c))
    if v is not None:
     vals.append(v)
     idxs.append(i)
  if len(vals) >= 4:
   q1, q3 = np.quantile(vals, [0.25, 0.75])
   iqr = q3 - q1
   b = bounds.get(c) or (specs.get(c) or {}).get('bounds') or {}
   lo, hi = (b.get('lo'), b.get('hi'))
   for i, v in zip(idxs, vals):
    flag = None
    if lo is not None and v < lo:
     flag = 'below_physical_lo'
    elif hi is not None and v > hi:
     flag = 'above_physical_hi'
    elif iqr > 0 and v < q1 - 1.5 * iqr:
     flag = 'iqr_candidate_low'
    elif iqr > 0 and v > q3 + 1.5 * iqr:
     flag = 'iqr_candidate_high'
    if flag:
     anomalies.append({'record_id': rows[i].get('_src_row'), 'field': c, 'value': rows[i].get(c), 'flag': flag, 'decision': 'retain_with_flag'})
 cleaned = []
 for i in keep:
  out = {'record_id': rows[i].get('_src_row')}
  for c in rows[i]:
   if not c.startswith('_'):
    out[c] = rows[i][c]
  cleaned.append(out)
 meta = {'rows_raw': len(rows), 'rows_kept': len(keep), 'exact_duplicates_removed': len(exact_drop), 'key_duplicates_removed': len(key_drop), 'duplicate_details': dup_details, 'removed_records': removed, 'anomalies_retained_with_flag': anomalies, 'field_alignment': alignment, 'key_fields': key_fields, 'missing_by_field': {}, 'no_imputation': True, 'outlier_policy': 'flag_only'}
 for c in rows[0] if rows else {}:
  if c.startswith('_'):
   continue
  counts = Counter((classified.get((i, c)) for i in keep))
  meta['missing_by_field'][c] = {str(k): v for k, v in counts.items()}
 return (cleaned, numeric, meta)
def numeric_vectors(rows, numeric):
 out = {}
 for c in sorted(numeric):
  vals = []
  for r in rows:
   if classify(r.get(c)) in {'valid', 'true_zero'}:
    v = parse_number(r.get(c))
    if v is not None:
     vals.append(v)
  out[c] = np.asarray(vals, float)
 return out
def grouped_vectors(rows, numeric, group_field):
 display = {}
 for r in rows:
  key = norm_text(r.get(group_field))
  if key:
   display.setdefault(key, str(r.get(group_field)).strip())
 labels = sorted(display)
 features = sorted(set(numeric) - {group_field})
 values = {c: {lab: [] for lab in labels} for c in features}
 for r in rows:
  lab = norm_text(r.get(group_field))
  if lab not in display:
   continue
  for c in features:
   if classify(r.get(c)) in {'valid', 'true_zero'}:
    v = parse_number(r.get(c))
    if v is not None:
     values[c][lab].append(v)
 result = {}
 for c in features:
  used = [lab for lab in labels if len(values[c][lab]) >= 2]
  if len(used) >= 2:
   result[c] = ([np.asarray(values[c][lab], float) for lab in used], [display[lab] for lab in used])
 return result
def analyze_table(table_id, cleaned, numeric, specs, case, workorder_text):
 group_field = choose_group(cleaned, numeric, specs, case)
 if group_field:
  numeric = set(numeric) - {group_field}
 target = choose_target(cleaned, numeric, specs, case)
 if target == group_field:
  target = None
 vectors = numeric_vectors(cleaned, numeric)
 units = {c: (specs.get(c) or {}).get('unit') for c in numeric}
 out = {'table_id': table_id, 'group_field': group_field, 'target_field': target, 'units': units, 'descriptive': {}, 'group_comparisons': {}, 'correlations': {}, 'regressions': {}, 'interpretation': []}
 for c, vals in vectors.items():
  out['descriptive'][c] = INF.describe(vals, unit=units.get(c))
 if group_field:
  gdata = grouped_vectors(cleaned, numeric, group_field)
  for c, (groups, labels) in gdata.items():
   if len(groups) == 2:
    res = INF.two_independent(groups[0], groups[1], labels=tuple(labels))
   else:
    res = INF.multi_independent(groups, labels)
   res['feature'] = c
   res['unit'] = units.get(c)
   for group_desc in res.get('descriptive', {}).values():
    group_desc['unit'] = units.get(c)
   out['group_comparisons'][c] = res
 if target:
  predictors = [c for c in sorted(numeric) if c != target and c != group_field]
  for c in predictors:
   xs, ys = ([], [])
   for r in cleaned:
    if classify(r.get(c)) in {'valid', 'true_zero'} and classify(r.get(target)) in {'valid', 'true_zero'}:
     xv, yv = (parse_number(r.get(c)), parse_number(r.get(target)))
     if xv is not None and yv is not None:
      xs.append(xv)
      ys.append(yv)
   if len(xs) >= 4:
    corr = INF.correlation(xs, ys)
    corr['predictor'], corr['outcome'] = (c, target)
    out['correlations'][c] = corr
    out['regressions']['simple_' + c] = INF.simple_ols(xs, ys)
  if re.search('regress|回归|multivariate|多因素|多元|predict|预测|model|模型', workorder_text, re.I) and len(predictors) >= 1:
   mat, ys = ([], [])
   for r in cleaned:
    vals = [parse_number(r.get(c)) if classify(r.get(c)) in {'valid', 'true_zero'} else None for c in predictors]
    yv = parse_number(r.get(target)) if classify(r.get(target)) in {'valid', 'true_zero'} else None
    if yv is not None and all((v is not None for v in vals)):
     mat.append(vals)
     ys.append(yv)
   if len(mat) > len(predictors) + 2:
    out['regressions']['multivariate'] = INF.multivariate_ols(np.asarray(mat), np.asarray(ys), predictors)
 elif not group_field:
  cols = sorted(numeric)
  for i, a in enumerate(cols):
   for b in cols[i + 1:]:
    xs, ys = ([], [])
    for r in cleaned:
     if classify(r.get(a)) in {'valid', 'true_zero'} and classify(r.get(b)) in {'valid', 'true_zero'}:
      xv, yv = (parse_number(r.get(a)), parse_number(r.get(b)))
      if xv is not None and yv is not None:
       xs.append(xv)
       ys.append(yv)
    if len(xs) >= 4:
     out['correlations']['%s__%s' % (a, b)] = INF.correlation(xs, ys) | {'x': a, 'y': b}
 apply_family_corrections(out)
 out['interpretation'] = [interpret_comparison(f, r) for f, r in out['group_comparisons'].items()]
 out['interpretation'] += [interpret_correlation(f + ' → ' + target if target else r.get('x', f) + ' × ' + r.get('y', ''), r) for f, r in out['correlations'].items()]
 out['interpretation'] += [interpret_regression(name[len('simple_'):] + ' → ' + target + ' 的简单回归' if name.startswith('simple_') and target else '多变量 OLS', r) for name, r in out['regressions'].items()]
 return out
def apply_family_corrections(out):
 comparisons = list(out['group_comparisons'].values())
 for r, ph in zip(comparisons, INF.holm([r.get('primary_test', {}).get('p') for r in comparisons])):
  if r.get('primary_test'):
   r['primary_test']['p_holm_across_features'] = ph
 corrs = list(out['correlations'].values())
 for method in ('pearson', 'spearman'):
  for r, ph in zip(corrs, INF.holm([r.get(method, {}).get('p') for r in corrs])):
   if r.get(method):
    r[method]['p_holm_across_family'] = ph
 for name, reg in out['regressions'].items():
  if name.startswith('simple_') and reg.get('slope'):
   c = name[len('simple_'):]
   if c in out['correlations']:
    reg['slope']['p_holm_across_family'] = out['correlations'][c]['pearson'].get('p_holm_across_family')
 out['multiple_testing'] = {'omnibus_features': 'Holm across numeric features', 'correlation_family': 'Holm across all pairs/outcome predictors, separately for Pearson and Spearman', 'posthoc': 'Tukey/Games-Howell familywise or Dunn-Holm', 'multivariate_coefficients': 'Holm across non-intercept predictors'}
 return out
def interpret_comparison(feature, res):
 if res.get('status') == 'not_computable':
  return '%s：无法检验（%s）。' % (feature, res.get('reason'))
 test = res.get('primary_test', {})
 method = test.get('method', '检验')
 p = test.get('p')
 p_adj = test.get('p_holm_across_features')
 effect = res.get('effect_size', {})
 est = effect.get('estimate')
 lo, hi = (effect.get('lower'), effect.get('upper'))
 sig = p_adj is not None and p_adj < res.get('alpha', 0.05)
 ptxt = 'p=%.4g' % p if p is not None else 'p 不可计算'
 if p_adj is not None:
  ptxt += '；跨字段 Holm p=%.4g' % p_adj
 etxt = '效应量不可计算'
 if est is not None:
  etxt = '%s=%.4g' % (effect.get('name', 'effect'), est)
  if lo is not None and hi is not None:
   etxt += '（95%%CI %.4g～%.4g，%s）' % (lo, hi, effect.get('method', ''))
 return '%s：%s，%s，%s；%s（α=0.05）。%s' % (feature, method, ptxt, etxt, '无法作统计显著性判断' if p is None else '统计上差异有统计学意义' if sig else '统计上差异未达到统计学显著', '关联结果不作因果解释；区间反映估计不确定性，不是个体观测范围。')
def interpret_correlation(name, res):
 if res.get('status') == 'not_computable':
  return '%s：相关分析不可计算（%s）。' % (name, res.get('reason'))
 primary = res.get('primary', 'Pearson')
 block = res['pearson'] if primary == 'Pearson' else res['spearman']
 estimate = block.get('r') if primary == 'Pearson' else block.get('rho')
 ci = block.get('ci95', {})
 direction = '正相关' if estimate > 0 else '负相关' if estimate < 0 else '近零相关'
 p_raw = block.get('p')
 p_adj = block.get('p_holm_across_family')
 sig = p_adj is not None and p_adj < 0.05
 ptxt = ('p=%.4g' % p_raw if p_raw is not None else 'p 不可计算') + ('，Holm p=%.4g' % p_adj if p_adj is not None else '')
 return '%s：主报告 %s，估计值=%.4g（95%%CI %.4g～%.4g），%s，方向为%s，统计上%s。区间为 Fisher z %s；相关不代表因果，也不证明存在线性机制。' % (name, primary, estimate, ci.get('lower'), ci.get('upper'), ptxt, direction, '达到显著' if sig else '未达到显著', '近似' if primary == 'Spearman' else '变换')
def interpret_regression(name, res):
 if res.get('status') == 'not_computable':
  return '%s：回归不可计算（%s）。' % (name, res.get('reason'))
 if 'slope' in res:
  s = res['slope']
  ci = s.get('ci95', {})
  ptxt = ('p=%.4g' % s['p'] if s.get('p') is not None else 'p 不可计算') + ('，Holm p=%.4g' % s['p_holm_across_family'] if s.get('p_holm_across_family') is not None else '')
  return '%s：探索性简单 OLS 斜率=%.5g（95%%CI %.5g～%.5g），%s，R²=%s。斜率表示预测变量每增加 1 个单位时结局平均变化量；残差正态性见结果，不能据此单独作因果解释。' % (name, s.get('estimate'), ci.get('lower'), ci.get('upper'), ptxt, '%.4f' % res['r_squared'] if res.get('r_squared') is not None else '不可计算')
 coeffs = res.get('coefficients', [])
 sig_names = [c['name'] for c in coeffs if c['name'] != 'intercept' and c.get('p_holm_across_predictors', c.get('p')) is not None and (c.get('p_holm_across_predictors', c.get('p')) < 0.05)]
 return '%s：多元 OLS 调整后 R²=%s，跨预测变量 Holm 校正后 p<0.05 的系数为 %s。各系数均给出 95%%CI；VIF 与残差诊断用于判断共线性和模型适用性，结果仍属关联分析。' % (name, '%.4f' % res['adjusted_r_squared'] if res.get('adjusted_r_squared') is not None else '不可计算', ', '.join(sig_names) if sig_names else '无')
def sha256_file(path):
 h = hashlib.sha256()
 with open(path, 'rb') as fh:
  for chunk in iter(lambda: fh.read(1024 * 1024), b''):
   h.update(chunk)
 return h.hexdigest()
def table_fingerprint(rows):
 public = []
 for r in rows:
  item = {}
  for k, v in r.items():
   if k.startswith('_'):
    continue
   num = parse_number(v)
   item[k] = ('__num__', float(num)) if num is not None else ('__txt__', norm_text(v))
  public.append(item)
 payload = json.dumps(public, ensure_ascii=False, sort_keys=True)
 return hashlib.sha256(payload.encode('utf-8')).hexdigest()
def make_charts(outdir, analysis, cleaned):
 paths = []
 if not HAS_MPL:
  return (paths, 'matplotlib unavailable')
 chartdir = os.path.join(outdir, 'charts')
 os.makedirs(chartdir, exist_ok=True)
 safe = re.sub('[^A-Za-z0-9_.-]+', '_', analysis['table_id'])
 gf = analysis.get('group_field')
 if gf:
  for feature, res in analysis.get('group_comparisons', {}).items():
   labels = res.get('labels', [])
   data = []
   for lab in labels:
    vals = []
    for r in cleaned:
     if norm_text(r.get(gf)) == norm_text(lab) and classify(r.get(feature)) in {'valid', 'true_zero'}:
      v = parse_number(r.get(feature))
      if v is not None:
       vals.append(v)
    data.append(vals)
   if len(data) < 2:
    continue
   fig, ax = plt.subplots(figsize=(5.2, 3.8), dpi=120)
   try:
    ax.boxplot(data, tick_labels=labels)
   except TypeError:
    ax.boxplot(data, labels=labels)
   ax.set_title('%s by %s' % (feature, gf))
   ax.set_ylabel(feature + (' (%s)' % res['unit'] if res.get('unit') else ''))
   fig.tight_layout()
   path = os.path.join(chartdir, '%s_box_%s.png' % (safe, feature))
   fig.savefig(path)
   plt.close(fig)
   paths.append(os.path.relpath(path, outdir))
 else:
  target = analysis.get('target_field')
  corrs = analysis.get('correlations', {})
  if target:
   ranked = sorted(corrs.items(), key=lambda kv: abs(kv[1].get('pearson', {}).get('r') or 0), reverse=True)[:4]
   for feature, corr in ranked:
    xs, ys = ([], [])
    for r in cleaned:
     xv, yv = (parse_number(r.get(feature)), parse_number(r.get(target)))
     if xv is not None and yv is not None:
      xs.append(xv)
      ys.append(yv)
    if len(xs) < 3:
     continue
    fig, ax = plt.subplots(figsize=(5.2, 3.8), dpi=120)
    ax.scatter(xs, ys, s=10, alpha=0.65)
    if np.std(xs) > 0:
     b, a = np.polyfit(xs, ys, 1)
     grid = np.linspace(min(xs), max(xs), 100)
     ax.plot(grid, b * grid + a, color='black', linewidth=1)
    ax.set_xlabel(feature)
    ax.set_ylabel(target)
    ax.set_title('r=%.4f, n=%d' % (corr['pearson']['r'], corr['n']))
    fig.tight_layout()
    path = os.path.join(chartdir, '%s_scatter_%s.png' % (safe, feature))
    fig.savefig(path)
    plt.close(fig)
    paths.append(os.path.relpath(path, outdir))
 return (paths, None)
def _fmt(v, sig=5):
 if v is None:
  return 'NA'
 try:
  return '%.*g' % (sig, float(v))
 except Exception:
  return str(v)
def render_report(case_id, results, charts):
 lines = ['# 统计分析与结果解读报告', '', '案例：`%s`' % case_id, '', '> 数字由 `results.json` 同源生成；所有区间为 95% 区间，显著性阈值为 0.05。描述与关联结果不作因果推断。', '']
 for t in results['tables']:
  lines += ['## 数据表：%s' % t['table_id'], '']
  cl = t['cleaning']
  lines += ['### 数据口径', '', '- 原始行数：%d；纳入行数：%d；精确重复剔除：%d；主键重复剔除：%d。' % (cl['rows_raw'], cl['rows_kept'], cl['exact_duplicates_removed'], cl['key_duplicates_removed']), '- 缺失/未检出/低于检出限不填补；异常值仅标记不剔除（%d 条）。' % len(cl['anomalies_retained_with_flag']), '- 分组字段：`%s`；结局字段：`%s`。' % (t.get('group_field'), t.get('target_field')), '']
  meta = t.get('load_meta', {})
  if meta.get('engine') == 'sqlite3':
   lines += ['### SQLite 字段与查询证据', '', '- 实际只读查询：`%s`。' % meta.get('query'), '', '| 字段 | 声明类型 | 非空 | 主键 |', '|---|---|---|---|']
   for col in meta.get('schema', []):
    lines.append('| %s | %s | %s | %s |' % (col['name'], col.get('declared_type') or '', col.get('not_null'), col.get('primary_key')))
   lines.append('')
  lines += ['### 逐字段质量', '', '| 字段 | 有效/合法 | 录入缺失 | 未检测 | 低于检出限 | 非法数值 | 不可用率 |', '|---|---:|---:|---:|---:|---:|---:|']
  for f, counts in cl['missing_by_field'].items():
   valid = counts.get('valid', 0) + counts.get('true_zero', 0) + counts.get('valid_text', 0)
   unavailable = counts.get('entry_missing', 0) + counts.get('not_detected', 0) + counts.get('below_lod', 0) + counts.get('invalid', 0)
   total = sum(counts.values())
   lines.append('| %s | %d | %d | %d | %d | %d | %.2f%% |' % (f, valid, counts.get('entry_missing', 0), counts.get('not_detected', 0), counts.get('below_lod', 0), counts.get('invalid', 0), 100 * unavailable / total if total else 0.0))
  lines.append('')
  lines += ['### 描述统计', '', '| 字段 | n | 均值 (95%CI) | 样本SD | 中位数 [Q1,Q3] | min～max | 单位 |', '|---|---:|---|---:|---|---|---|']
  for f, d in t['descriptive'].items():
   if not d.get('n'):
    continue
   ci = d.get('mean_ci95', {})
   lines.append('| %s | %d | %.5g [%.5g, %.5g] | %.5g | %.5g [%.5g, %.5g] | %.5g～%.5g | %s |' % (f, d['n'], d['mean'], ci.get('lower') if ci.get('lower') is not None else float('nan'), ci.get('upper') if ci.get('upper') is not None else float('nan'), d.get('sd_sample') or float('nan'), d['median'], d['q1'], d['q3'], d['min'], d['max'], d.get('unit') or ''))
  lines.append('')
  if t['group_comparisons']:
   lines += ['### 推断统计、效应量与解释', '']
   for f, r in t['group_comparisons'].items():
    test = r.get('primary_test', {})
    lines.append('#### %s' % f)
    lines.append('- 主检验：`%s`，结果：`%s`。' % (test.get('method'), json.dumps(test, ensure_ascii=False)))
    lines.append('- 方法选择：`%s`。' % r.get('decision_rule'))
    lines.append('- 效应量：`%s`。' % json.dumps(r.get('effect_size'), ensure_ascii=False))
    if r.get('mean_difference'):
     lines.append('- 均值差：`%s`。' % json.dumps(r['mean_difference'], ensure_ascii=False))
    if r.get('posthoc'):
     lines.append('- 事后比较：`%s`，共 %d 对；每对包含校正后 p 值及相应的差值或效应量区间。' % (r['posthoc']['method'], len(r['posthoc']['comparisons'])))
     lines.append('')
     lines.append('| 对比 | 校正后 p | 差值或效应量（95%CI） |')
     lines.append('|---|---:|---|')
     comparisons = r['posthoc']['comparisons']
     for comp in comparisons:
      pair = ' vs '.join(comp.get('pair', []))
      if 'p_holm' in comp:
       pval = comp.get('p_holm')
       eff = comp.get('rank_biserial_first_minus_second', {})
       valtxt = 'rank-biserial %s [%s, %s]' % (_fmt(eff.get('estimate')), _fmt(eff.get('lower')), _fmt(eff.get('upper')))
      else:
       pval = comp.get('p')
       eff = comp.get('hedges_g_first_minus_second', {})
       ci = comp.get('ci95', {})
       valtxt = '均值差 %s [%s, %s]；Hedges g %s [%s, %s]' % (_fmt(comp.get('mean_difference_first_minus_second')), _fmt(ci.get('lower')), _fmt(ci.get('upper')), _fmt(eff.get('estimate')), _fmt(eff.get('lower')), _fmt(eff.get('upper')))
      lines.append('| %s | %s | %s |' % (pair, _fmt(pval, 4), valtxt))
     lines.append('')
    lines.append('- 解释：%s' % next((x for x in t['interpretation'] if x.startswith(f + '：')), ''))
    lines.append('')
  if t['correlations']:
   lines += ['### 相关分析', '', '| 预测变量 | n | Pearson r (95%CI), p | Spearman ρ (95%CI), p | 主报告 |', '|---|---:|---|---|---|']
   for f, r in t['correlations'].items():
    p, s = (r['pearson'], r['spearman'])
    lines.append('| %s | %d | %.5g [%.5g, %.5g], %.4g | %.5g [%.5g, %.5g], %.4g | %s |' % (f, r['n'], p['r'], p['ci95']['lower'], p['ci95']['upper'], p['p'], s['rho'], s['ci95']['lower'], s['ci95']['upper'], s['p'], r['primary']))
   lines.append('')
  if t['regressions']:
   lines += ['### 回归分析', '', '```json', json.dumps(t['regressions'], ensure_ascii=False, indent=2), '```', '']
  if t.get('charts'):
   lines += ['### 图表', '']
   for ch in t['charts']:
    lines.append('- `%s`' % ch)
   lines.append('')
  if t.get('interpretation'):
   lines += ['### 结果解释（与计算结果同源）', '']
   for sentence in t['interpretation']:
    lines.append('- %s' % sentence)
   lines.append('')
 lines += ['## 复现与限制', '', '- 原始输入快照、清洗记录、运行日志、分析代码与结果文件均随结果保存。', '- 缺失与异常口径见各表 cleaning 字段；不能把缺失当作 0，也不能把均值区间当作个体取值范围。', '- p<0.05 仅表示在当前模型与假设下与零假设不相容，不等于证明有效或具有实际重要性；应结合效应量、区间与研究背景判断。', '']
 return '\n'.join(lines)
def map_contract_field(name, results, artifacts):
 n = name.lower().replace('-', '_')
 descriptive = {t['table_id']: t['descriptive'] for t in results['tables']}
 inferential = {t['table_id']: {'group_comparisons': t['group_comparisons'], 'correlations': t['correlations'], 'regressions': t['regressions']} for t in results['tables']}
 effects = {t['table_id']: {'omnibus': {f: r.get('effect_size') for f, r in t['group_comparisons'].items()}, 'pairwise': {f: r.get('posthoc', {}).get('comparisons', []) for f, r in t['group_comparisons'].items()}, 'correlations': {f: {'pearson_r': r['pearson'].get('r'), 'spearman_rho': r['spearman'].get('rho')} for f, r in t['correlations'].items()}} for t in results['tables']}
 cis = {t['table_id']: {'mean_ci95': {f: d.get('mean_ci95') for f, d in t['descriptive'].items()}, 'comparison_effects': {f: r.get('effect_size') for f, r in t['group_comparisons'].items()}, 'mean_differences': {f: r.get('mean_difference', r.get('mean_difference_sensitivity')) for f, r in t['group_comparisons'].items()}, 'posthoc': {f: r.get('posthoc', {}).get('comparisons', []) for f, r in t['group_comparisons'].items()}, 'correlations': {f: {'pearson': r['pearson'].get('ci95'), 'spearman': r['spearman'].get('ci95')} for f, r in t['correlations'].items()}, 'regressions': t['regressions']} for t in results['tables']}
 interpretations = {t['table_id']: t['interpretation'] for t in results['tables']}
 if any((k in n for k in ('exception', 'issue', 'failure', 'uncertainty', '异常', '失败', '不确定'))):
  return {'notes': results['notes'], 'tables': {t['table_id']: {'missing_by_field': t['cleaning']['missing_by_field'], 'duplicates_removed': [t['cleaning']['exact_duplicates_removed'], t['cleaning']['key_duplicates_removed']], 'anomalies_retained_with_flag': t['cleaning']['anomalies_retained_with_flag'], 'load_meta': t['load_meta'], 'chart_note': t.get('chart_note'), 'interpretation': t['interpretation']} for t in results['tables']}}
 if any((k in n for k in ('quality', 'evidence', 'reproduc', 'provenance', '质量', '证据', '复现', '溯源'))):
  return {'artifacts': artifacts, 'environment': results['environment'], 'methods': results['methods'], 'notes': results['notes']}
 if any((k in n for k in ('database', 'sqlite', 'query', 'sql', '数据库', '查询'))):
  return {t['table_id']: t['load_meta'] for t in results['tables']}
 if any((k in n for k in ('source', 'snapshot', 'raw', '来源', '快照'))):
  return {'run_log': artifacts['run_log'], 'code': artifacts['code'], 'load': {t['table_id']: t['load_meta'] for t in results['tables']}}
 if any((k in n for k in ('clean', '清洗'))):
  return artifacts['cleaned_tables']
 if 'descript' in n or '描述' in n:
  return descriptive
 if 'effect' in n or '效应' in n:
  return effects
 if 'interval' in n or 'confidence' in n or '区间' in n or ('置信' in n):
  return cis
 if 'interpret' in n or 'conclusion' in n or 'summary' in n or ('解释' in n) or ('结论' in n):
  return interpretations
 if any((k in n for k in ('infer', 'test', 'statistic', '统计', '检验'))):
  return inferential
 if any((k in n for k in ('analysis', 'result', '分析', '结果'))):
  return {'descriptive': descriptive, 'inferential': inferential, 'effect_sizes': effects, 'confidence_intervals': cis, 'interpretation': interpretations}
 if any((k in n for k in ('chart', 'figure', 'plot', '图'))):
  return artifacts['charts']
 if 'report' in n or '报告' in n:
  return artifacts['report']
 if 'log' in n or '日志' in n:
  return artifacts['run_log']
 if any((k in n for k in ('change', 'record', '记录'))):
  return artifacts['change_records']
 if 'code' in n or 'script' in n or '代码' in n:
  return artifacts['code']
 return {'value': {'descriptive': descriptive, 'inferential': inferential, 'interpretation': interpretations}, 'reason': 'semantic fallback mapping for contract field %s' % name}
def run_case(case_path, workdir, outdir, no_charts=False):
 os.makedirs(workdir, exist_ok=True)
 os.makedirs(outdir, exist_ok=True)
 case = json.load(open(case_path, 'r', encoding='utf-8-sig'))
 root = os.path.dirname(os.path.abspath(case_path))
 case_id = find_key(case, ALIASES['case_id']) or os.path.basename(case_path)
 specs, aliases, metadata_paths, metadata_errors = field_specs(case, root)
 rules = find_key(case, ALIASES['rules']) or {}
 workorder = find_key(case, ALIASES['workorder']) or []
 workorder_text = json.dumps(workorder, ensure_ascii=False)
 task_md = os.path.join(root, 'task.md')
 if os.path.isfile(task_md):
  workorder_text += '\n' + open(task_md, 'r', encoding='utf-8-sig').read()
 files = sorted(set(collect_paths(case, root, exclude_dirs=[workdir, outdir]) + metadata_paths))
 rawdir = os.path.join(outdir, 'raw')
 os.makedirs(rawdir, exist_ok=True)
 tables = []
 notes = list(metadata_errors)
 input_hashes = {}
 snapshot_map = {}
 for path in files:
  input_hashes[path] = sha256_file(path)
  snap = os.path.join(rawdir, os.path.basename(path))
  if os.path.exists(snap) and os.path.abspath(snap) != os.path.abspath(path) and (sha256_file(snap) != input_hashes[path]):
   snap = os.path.join(rawdir, input_hashes[path][:12] + '_' + os.path.basename(path))
  if not os.path.exists(snap):
   shutil.copyfile(path, snap)
  snapshot_map[path] = os.path.relpath(snap, outdir)
  try:
   if path in metadata_paths:
    continue
   if path.lower().endswith(('.db', '.sqlite', '.sqlite3')):
    tables.extend(load_sqlite(path))
   else:
    rows, cols, meta = load_delimited(path)
    tables.append({'id': os.path.basename(path), 'source': path, 'table': None, 'rows': rows, 'columns': cols, 'load_meta': meta})
  except Exception as exc:
   notes.append('load_error=%s:%s' % (path, exc))
 if not tables:
  notes.append('no_readable_input_table')
 candidates = []
 for t in tables:
  if t.get('load_meta', {}).get('error'):
   notes.append('load_error=%s:%s' % (t['id'], t['load_meta']['error']))
   continue
  overlap = set(t.get('columns', [])) & (set(specs) | set(aliases))
  if specs and (not overlap):
   notes.append('table_skipped_no_dictionary_overlap=%s' % t['id'])
   continue
  candidates.append(t)
 unique = {}
 source_aliases = defaultdict(list)
 for t in candidates:
  fp = table_fingerprint(t['rows'])
  source_aliases[fp].append(t['id'])
  if fp not in unique or len(t['rows']) > len(unique[fp]['rows']):
   unique[fp] = t
 selected = list(unique.values())
 for fp, ids in source_aliases.items():
  if len(ids) > 1:
   notes.append('equivalent_sources_analyzed_once=%s' % ','.join(ids))
 analyses, artifacts_cleaned = ([], {})
 for t in selected:
  cleaned, numeric, cleaning = clean_table(t, specs, aliases, rules)
  a = analyze_table(t['id'], cleaned, numeric, specs, case, workorder_text)
  a['cleaning'] = cleaning
  a['interpretation'].insert(0, '数据口径：原始 %d 行，纳入 %d 行；精确重复 %d 行、主键重复 %d 行已记录；缺失不填补，%d 条异常仅标记并保留。' % (cleaning['rows_raw'], cleaning['rows_kept'], cleaning['exact_duplicates_removed'], cleaning['key_duplicates_removed'], len(cleaning['anomalies_retained_with_flag'])))
  a['source'] = t['source']
  a['load_meta'] = t['load_meta']
  if no_charts:
   charts, chart_note = ([], None)
  else:
   try:
    charts, chart_note = make_charts(outdir, a, cleaned)
   except Exception as exc:
    charts, chart_note = ([], 'chart generation failed: %s' % exc)
  a['charts'] = charts
  if chart_note:
   a['chart_note'] = chart_note
  if no_charts:
   a['chart_note'] = 'skipped by --no-charts'
  safe = re.sub('[^A-Za-z0-9_.-]+', '_', t['id'])
  cpath = os.path.join(outdir, 'cleaned', safe + '.csv')
  os.makedirs(os.path.dirname(cpath), exist_ok=True)
  cols = list(cleaned[0].keys()) if cleaned else ['record_id']
  with open(cpath, 'w', newline='', encoding='utf-8') as fh:
   w = csv.DictWriter(fh, fieldnames=cols)
   w.writeheader()
   w.writerows(cleaned)
  artifacts_cleaned[t['id']] = os.path.relpath(cpath, outdir)
  analyses.append(a)
 results = {'case_id': case_id, 'alpha': 0.05, 'confidence_level': 0.95, 'tables': analyses, 'workorder': workorder, 'notes': notes, 'methods': {'inference_version': INF.VERSION, 'bootstrap_seed': INF.BOOTSTRAP_SEED, 'bootstrap_B': INF.BOOTSTRAP_B, 'multiple_comparison': 'Tukey/Games-Howell familywise or Dunn-Holm', 'effect_size_ci': 'documented per effect in results; methods include noncentral F, Fisher z, normal approximation and seeded percentile bootstrap'}, 'environment': {'python': sys.version.split()[0], 'numpy': np.__version__, 'scipy': scipy.__version__, 'matplotlib_available': HAS_MPL}}
 def dump(name, obj):
  path = os.path.join(outdir, name)
  with open(path, 'w', encoding='utf-8') as fh:
   json.dump(obj, fh, ensure_ascii=False, indent=2, allow_nan=False)
  return os.path.relpath(path, outdir)
 results_path = dump('results.json', results)
 charts_all = [c for t in analyses for c in t.get('charts', [])]
 report_path = os.path.join(outdir, 'report.md')
 with open(report_path, 'w', encoding='utf-8') as fh:
  fh.write(render_report(case_id, results, charts_all))
 change_records = []
 for t in analyses:
  for r in t['cleaning']['removed_records']:
   change_records.append({'table': t['table_id'], 'kind': 'row_removed', **r})
  for r in t['cleaning']['anomalies_retained_with_flag']:
   change_records.append({'table': t['table_id'], 'kind': 'anomaly_retained', **r})
  for r in t['cleaning']['field_alignment']:
   change_records.append({'table': t['table_id'], 'kind': 'field_alignment', **r})
 change_path = dump('change_records.json', change_records)
 code_dir = os.path.join(outdir, 'code')
 os.makedirs(code_dir, exist_ok=True)
 code_files = {}
 for src in (os.path.abspath(__file__), os.path.abspath(INF.__file__)):
  dst = os.path.join(code_dir, os.path.basename(src))
  shutil.copyfile(src, dst)
  code_files[os.path.basename(src)] = {'path': os.path.relpath(dst, outdir), 'sha256': sha256_file(dst)}
 runlog_path = dump('run_log.json', {'case_id': case_id, 'files': files, 'notes': notes, 'input_sha256': input_hashes, 'input_snapshots': snapshot_map, 'code': code_files, 'environment': results['environment']})
 diffs = []
 for t in analyses:
  cpath = os.path.join(outdir, artifacts_cleaned[t['table_id']])
  rows, _, _ = load_delimited(cpath)
  for f, d in t['descriptive'].items():
   vals = [parse_number(r.get(f)) for r in rows if classify(r.get(f)) in {'valid', 'true_zero'}]
   vals = [v for v in vals if v is not None]
   if d.get('n') != len(vals):
    diffs.append('%s.%s.n results=%s recomputed=%s' % (t['table_id'], f, d.get('n'), len(vals)))
   elif vals and abs(d['mean'] - float(np.mean(vals))) > 1e-08 * max(1, abs(d['mean'])):
    diffs.append('%s.%s.mean differs' % (t['table_id'], f))
 consistency = {'passed': not diffs, 'diffs': diffs}
 artifacts = {'cleaned_tables': artifacts_cleaned, 'results': results_path, 'report': os.path.relpath(report_path, outdir), 'charts': charts_all, 'change_records': change_path, 'run_log': runlog_path, 'code': code_files}
 contract = find_key(case, ALIASES['output_contract'])
 if isinstance(contract, dict):
  contract_out = {k: map_contract_field(k, results, artifacts) for k in contract}
 elif isinstance(contract, list):
  if all((isinstance(x, str) for x in contract)):
   contract_out = {x: map_contract_field(x, results, artifacts) for x in contract}
  elif all((isinstance(x, dict) and (x.get('name') or x.get('field')) for x in contract)):
   contract_out = {str(x.get('name') or x.get('field')): map_contract_field(str(x.get('name') or x.get('field')), results, artifacts) for x in contract}
  else:
   contract_out = [map_contract_field(str(i), results, artifacts) for i in range(len(contract))]
 else:
  contract_out = {'_note': 'output_contract absent or unrecognized; complete results are in results.json', 'results': results_path}
 execution_issues = [t['chart_note'] for t in analyses if t.get('chart_note') and t.get('chart_note') != 'skipped by --no-charts'] + [t['table_id'] + ': ' + t['load_meta']['error'] for t in analyses if t.get('load_meta', {}).get('error')] + [t['table_id'] + '.' + f + ': ' + r.get('status', '') for t in analyses for f, r in t['group_comparisons'].items() if r.get('status') in {'partial', 'not_computable'}] + [n for n in notes if n.startswith(('load_error=', 'dictionary_load_error=')) or n == 'no_readable_input_table']
 if not analyses:
  reason = '; '.join(execution_issues) or 'no analyzable table'
  if isinstance(contract, dict):
   contract_out = {k: {'value': None, 'reason': reason} for k in contract}
  elif isinstance(contract, list):
   contract_out = [{'value': None, 'reason': reason} for _ in contract]
 result = {'case_id': case_id, 'status': 'completed' if not diffs and (not execution_issues) else 'partial', 'output_contract': contract_out, 'artifacts': artifacts, 'sources': {'case_json': os.path.abspath(case_path), 'files': files, 'input_sha256': input_hashes}, 'uncertainty': ['效应量与区间采用 results.methods 及各条目中注明的方法；小样本、偏态、并列秩及模型诊断不足时需谨慎解释。', '缺失与异常处置采用保守默认；若工单要求其他口径，须按工单另行记录并复核。'], 'change_records': change_records, 'consistency_check': consistency, 'execution_issues': execution_issues, 'notes': notes, 'pipeline': {'name': 'sci-stats-interpret', 'version': VERSION, 'deterministic_except_seeded_bootstrap': True}}
 if isinstance(contract_out, dict):
  for key, value in contract_out.items():
   result.setdefault(key, value)
 dump('result.json', result)
 return result
def main(argv=None):
 if argv is None:
  argv = sys.argv[1:]
 if not argv:
  argv = ['run', '/input/case.json', '/app/work', '--outdir', '/app/output']
 ap = argparse.ArgumentParser(description='统计分析与结果解读流水线')
 sub = ap.add_subparsers(dest='cmd', required=True)
 p = sub.add_parser('inspect')
 p.add_argument('case_json')
 p = sub.add_parser('run')
 p.add_argument('case_json')
 p.add_argument('workdir')
 p.add_argument('--outdir', required=True)
 p.add_argument('--no-charts', action='store_true')
 p = sub.add_parser('check')
 p.add_argument('outdir')
 p = sub.add_parser('db')
 p.add_argument('db_path')
 p.add_argument('sql')
 sub.add_parser('version')
 args = ap.parse_args(argv)
 if args.cmd == 'version':
  print(json.dumps({'name': 'sci-stats-interpret', 'version': VERSION, 'inference': INF.VERSION, 'python': sys.version.split()[0], 'numpy': np.__version__, 'scipy': scipy.__version__, 'matplotlib': HAS_MPL}, ensure_ascii=False))
  return 0
 if args.cmd == 'inspect':
  case = json.load(open(args.case_json, 'r', encoding='utf-8-sig'))
  specs, aliases, metadata_paths, metadata_errors = field_specs(case, os.path.dirname(os.path.abspath(args.case_json)))
  out = {'top_level_keys': sorted(case), 'case_id': find_key(case, ALIASES['case_id']), 'output_contract': find_key(case, ALIASES['output_contract']), 'dictionary_fields': sorted(specs), 'aliases': aliases, 'dictionary_files': metadata_paths, 'dictionary_errors': metadata_errors, 'workorder': find_key(case, ALIASES['workorder']), 'files': sorted(set(collect_paths(case, os.path.dirname(os.path.abspath(args.case_json))) + metadata_paths))}
  print(json.dumps(out, ensure_ascii=False, indent=2))
  return 0
 if args.cmd == 'run':
  result = run_case(args.case_json, args.workdir, args.outdir, args.no_charts)
  print(json.dumps({'status': result['status'], 'case_id': result['case_id'], 'consistency': result['consistency_check'], 'outdir': os.path.abspath(args.outdir)}, ensure_ascii=False, indent=2))
  return 0 if result['status'] == 'completed' else 1
 if args.cmd == 'check':
  result = json.load(open(os.path.join(args.outdir, 'result.json'), encoding='utf-8'))
  print(json.dumps(result.get('consistency_check'), ensure_ascii=False, indent=2))
  return 0 if result.get('status') == 'completed' and result.get('consistency_check', {}).get('passed') else 1
 if args.cmd == 'db':
  if not re.match('^\\s*(SELECT|WITH|PRAGMA)\\b', args.sql, re.I):
   print(json.dumps({'ok': False, 'error': 'only read-only SELECT/WITH/PRAGMA statements are allowed'}, ensure_ascii=False))
   return 2
  try:
   uri = 'file:' + os.path.abspath(args.db_path).replace('\\', '/') + '?mode=ro'
   conn = sqlite3.connect(uri, uri=True)
   try:
    cur = conn.execute(args.sql)
    print(json.dumps({'ok': True, 'columns': [d[0] for d in cur.description or []], 'rows': [list(r) for r in cur.fetchall()]}, ensure_ascii=False))
    return 0
   finally:
    conn.close()
  except sqlite3.Error as e:
   print(json.dumps({'ok': False, 'error': str(e)}, ensure_ascii=False))
   return 1
 return 0
if __name__ == '__main__':
 sys.exit(main())
