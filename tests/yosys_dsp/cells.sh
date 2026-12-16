# cells.sh: the DSP macros each case's netlist holds (after run.sh)
for f in /root/lmt/dspt/*.syn.json; do
	t=$(basename $f .syn.json)
	c=$(python3 -c "
import json, sys, collections
j = json.load(open('$f'))
m = j['modules']['${t}_syn']
print(' '.join(f'{k}x{v}' for k, v in sorted(collections.Counter(c['type'] for c in m['cells'].values() if 'MULT' in c['type']).items())))")
	echo "$t: $c"
done
