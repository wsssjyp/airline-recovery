"""Stable flight-record identity within an immutable input batch."""

import pandas as pd


def source_ids(values):
    return values.astype('string').str.strip().str.replace(r'^(\d+)\.0+$', r'\1', regex=True)


def with_recovery_ids(flights):
    flights = flights.copy()
    if 'recovery_id' in flights:
        return flights
    ids = source_ids(flights.get('唯一序列号', pd.Series(pd.NA, index=flights.index)))
    usable = ids.notna() & ids.ne('') & ~ids.duplicated(keep=False) & ~ids.str.startswith('row:')
    flights['recovery_id'] = [str(value) if valid else f'row:{position}'
                              for position, (value, valid) in enumerate(zip(ids, usable), 1)]
    return flights


def recovery_cohort(departures, start, end):
    """Counterfactual closure. Only events known at the start may remove a flight."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if not start < end <= start.normalize() + pd.Timedelta(days=1):
        raise ValueError("停航时间应在同一运行日内，最晚至次日零点")
    planned = pd.to_datetime(departures['计划离港时间'], format='mixed')
    eligible = (planned >= start.normalize()) & (planned < end)
    for field in ('实际离港时间', '取消时间'):
        if field not in departures:
            continue
        values = departures[field].astype('string').str.strip().replace({'-': pd.NA, '': pd.NA})
        times = pd.to_datetime(values, format='mixed', errors='coerce')
        if (eligible & values.notna() & times.isna()).any():
            raise ValueError(f"无法识别{field}，请核对航班数据")
        eligible &= times.isna() | (times > start)
    cohort = pd.Series('excluded', index=departures.index)
    cohort.loc[eligible & (planned < start)] = 'pending'
    cohort.loc[eligible & (planned >= start)] = 'closure'
    return cohort


def match_schedule(flights, schedule):
    """Return unique row replacements and auditable rejects, with no time-only fallback."""
    ids = flights['recovery_id'] if 'recovery_id' in flights else source_ids(
        flights.get('唯一序列号', pd.Series(pd.NA, index=flights.index)))
    unique = ids.notna() & ids.ne('') & ~ids.duplicated(keep=False)
    by_id = dict(zip(ids[unique], flights.index[unique]))
    submitted = source_ids(schedule.get('flight_id', pd.Series(pd.NA, index=schedule.index)))
    duplicates = submitted.duplicated(keep=False)
    accepted, rejected = {}, []
    for position, (flight_id, duplicate, row) in enumerate(zip(submitted, duplicates, schedule.itertuples()), 1):
        index = by_id.get(flight_id) if pd.notna(flight_id) else None
        if index is None:
            reason = 'unknown_flight_id'
        elif duplicate:
            reason = 'duplicate_schedule_id'
        elif pd.isna(row.new_time) or row.original_time != flights.at[index, '计划离港时间']:
            reason = 'invalid_schedule_time'
        else:
            accepted[index] = row.new_time
            continue
        rejected.append({'row': position, 'flightId': str(flight_id) if pd.notna(flight_id) else None,
                         'reason': reason})
    return accepted, rejected
