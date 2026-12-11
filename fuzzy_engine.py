"""Discrete fuzzy inference, standard library only."""
import math

def membership(x, points):
    if x < points[0][0] or x > points[-1][0]: return 0.0
    for (a,u),(b,v) in zip(points,points[1:]):
        if a <= x <= b: return u+(v-u)*(x-a)/(b-a)
    return points[-1][1]

def implication(a,b,kind):
    if kind=='mamdani': return min(a,b)
    if kind=='larsen': return a*b
    if kind=='kleene': return max(1-a,b)
    if kind=='lukasiewicz': return min(1,1-a+b)
    raise ValueError('Unknown implication')

def aggregate(values,kind):
    if not values: raise ValueError('Empty rule base')
    if kind=='max': return max(values)
    if kind=='min': return min(values)
    if kind=='prob_sum': return 1-math.prod(1-v for v in values)
    if kind=='bounded_sum': return min(1,sum(values))
    raise ValueError('Unknown aggregation')

def centroid(grid,mu):
    area=sum(mu)
    if area<=1e-15: return None
    return sum(x*m for x,m in zip(grid,mu))/area

def infer(kb, model, inputs, mechanism='truth', impl='mamdani', aggregation='max', fuzzy_input=None, step=1):
    """fuzzy_input maps grid values to grades for one-input composition.
    Singleton fuzzification is the default; all rules including alpha=0 apply.
    """
    if step<=0 or 100%step: raise ValueError('step must divide 100')
    spec=kb['models'][model]; names=spec['inputs']; rules=spec['rules']
    for name in names:
        if name not in inputs or not math.isfinite(inputs[name]) or not 0<=inputs[name]<=100:
            raise ValueError('Inputs must be finite and within 0..100: '+name)
    grid=list(range(0,101,step))
    terms=kb['variables']
    output=lambda label,y: membership(y,terms['suitability']['terms'][label])
    alphas=[min(membership(inputs[n],terms[n]['terms'][t]) for n,t in zip(names,r['if'])) for r in rules]
    if mechanism=='truth':
        mu=[aggregate([implication(a,output(r['then'],y),impl) for a,r in zip(alphas,rules)],aggregation) for y in grid]
    else:
        if len(names)!=1: raise ValueError('Composition requires one input')
        name=names[0]
        if fuzzy_input is None:
            # Include exact crisp value even when it is off the sampling grid.
            xgrid=sorted(set(grid+[inputs[name]])); aprime={x:float(x==inputs[name]) for x in xgrid}
        else:
            xgrid=grid; aprime={x:float(fuzzy_input.get(x,0)) for x in xgrid}
            if any(not 0<=v<=1 for v in aprime.values()): raise ValueError('Invalid fuzzy input')
        def rel(r,x,y): return implication(membership(x,terms[name]['terms'][r['if'][0]]),output(r['then'],y),impl)
        if mechanism=='relation_first':
            mu=[max(min(aprime[x],aggregate([rel(r,x,y) for r in rules],aggregation)) for x in xgrid) for y in grid]
        elif mechanism=='rule_first':
            mu=[aggregate([max(min(aprime[x],rel(r,x,y)) for x in xgrid) for r in rules],aggregation) for y in grid]
        else: raise ValueError('Unknown mechanism')
    return {'model':model,'inputs':inputs,'mechanism':mechanism,'implication':impl,'aggregation':aggregation,'step':step,'centroid':centroid(grid,mu),'alphas':alphas,'grid':grid,'membership':mu}
