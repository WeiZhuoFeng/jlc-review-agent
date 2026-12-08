import json
import sys

p = sys.argv[1]
d = json.load(open(p, encoding='utf-8'))

assert d['$schema'].endswith('draft-07/schema#'), 'draft-07'
assert d['additionalProperties'] is False, 'top-level must be strict'
assert set(d['required']) == {'schemaVersion', 'project', 'entries'}, 'top required'

m = d['x-stateTransitions']['matrix']
expect = {'null', 'inspect', 'plan', 'await_confirm', 'apply', 'verify', 'rejected', 'aborted'}
assert set(m) == expect, ('matrix keys', set(m) ^ expect)
assert m['await_confirm'] == ['apply', 'rejected', 'aborted'], 'gate'
assert m['apply'] == ['verify', 'aborted'], 'apply only to verify'
assert m['rejected'] == ['plan', 'aborted'], 'rejected must return to plan'
assert m['aborted'] == [], 'terminal'

e = d['definitions']['entry']
assert e['additionalProperties'] is False, 'entry strict'
for k in ('seq', 'id', 'ts', 'state', 'fromState', 'actor', 'target', 'evidence'):
    assert k in e['required'], ('missing required', k)

ts = e['properties']['ts']
assert ts['format'] == 'date-time' and 'Z|' in ts['pattern'], 'ts must carry timezone'

pp = d['properties']['project']['properties']['path']
assert '(?!/)' in pp['pattern'] and '(?![A-Za-z]:)' in pp['pattern'], 'path must be relative'

kinds = d['definitions']['entry']['properties']['evidence']['items']['properties']['kind']['enum']
assert 'local-drc-advisory' in kinds and 'client-drc' in kinds, 'evidence kinds'

cond = e['allOf'][0]
assert cond['if']['properties']['state']['const'] == 'apply', 'apply conditional'
assert set(cond['then']['required']) == {'approvedBy', 'approvalSource', 'diffHash'}, 'apply must be approved + bound'

body = json.dumps(d)
assert 'scripts/state.py' in json.dumps(d['x-appendOnly']), 'appendOnly owner'
assert 'scripts/state.py' in body, 'transition owner'

print('STRUCTURAL CHECKS PASSED (13 assertions)')
