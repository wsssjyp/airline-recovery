"""Same-day aircraft rotations. All times are local, as in the recovery snapshot."""
import pandas as pd

TURN_MINUTES = 40


def rotations(rows, ids, start, turn=TURN_MINUTES):
    """Build release times and cumulative slack, stopping at the next affected leg."""
    start = pd.Timestamp(start)
    ids = set(ids)
    result = {k: dict(ready=None, predecessor=None, lagSeconds=0, slackSeconds=[]) for k in ids}
    if '机尾号' not in rows or not ids:
        return result
    df = rows.copy()
    df['tail'] = df['机尾号'].astype('string').str.strip().str.upper()
    df = df[df['tail'].str.fullmatch('[A-Z0-9][A-Z0-9-]{2,}', na=False)
            & ~df['tail'].isin(['UNKNOWN', 'NONE', 'NIL', 'TBD', '0000'])].copy()
    df = df[df['tail'].isin(df.loc[df.recovery_id.isin(ids), 'tail'])].copy()
    for key, col in [('dep','计划离港时间'), ('arr','计划到港时间'), ('off','实际离港时间'),
                     ('on','实际到港时间'), ('cancel','取消时间')]:
        df[key] = pd.to_datetime(df[col], format='mixed', errors='coerce') if col in df else pd.NaT
    df = df[(df.dep.dt.normalize() == start.normalize()) & ~(df.cancel <= start)]
    df = df.sort_values(['tail','dep','recovery_id'])
    previous = owner = None
    for r in df.to_dict('records'):
        dep, arr, fid = r['dep'], r['arr'], r['recovery_id']
        if pd.isna(arr) or arr <= dep:
            previous = owner = None
            continue
        linked = (previous and previous['tail'] == r['tail']
                  and previous['计划到达站四字码'] == r['计划起飞站四字码']
                  and previous['arr'] <= dep and not r['off'] <= start and not r['on'] <= start)
        if linked:
            gap = dep - previous['arr']
            ground = min(gap, pd.Timedelta(minutes=turn))
            ready = projected + ground
            if owner:
                slack += int((gap-ground).total_seconds())
                if fid in ids:
                    result[fid].update(predecessor=owner, lagSeconds=int((dep-base).total_seconds())-slack)
                else:
                    result[owner]['slackSeconds'].append(slack)
            if fid in ids:
                result[fid]['ready'] = ready.isoformat()
        else:
            owner = None
            ready = dep
        if fid in ids:
            owner, base, slack = fid, dep, 0
        # Known events override plan. An aircraft still on the ground cannot leave before cutoff.
        if r['on'] <= start:
            projected = r['on']
        elif r['off'] <= start:
            projected = max(start, r['off'] + (arr-dep))
        else:
            projected = max(start, dep, ready) + (arr-dep)
        previous = r
    return result


def propagated(rule, delay_seconds):
    return sum(max(0, delay_seconds-s) for s in rule['slackSeconds'])
