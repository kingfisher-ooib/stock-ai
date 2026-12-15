"""Inspect a bounded, secondary 2024 archive; never calculate returns."""
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

from stock_ai.data.jquants_range import audit_jquants_range
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes

ROOT = Path(__file__).resolve().parents[1]


def main():
    plan_path = ROOT / 'data/results/secondary-history-2024-inspection-plan-2026-12-03-v2.json'
    plan_sha = 'a73dbcf9273308ad09793abca7a5f0ea0a6806e4a96eacd28d0f3b24a878a029'
    plan = json.loads(verified_bytes(plan_path, plan_sha))
    if (plan['role'] != 'offline_secondary_2024_metadata_scoped_inspection_not_backtest'
            or plan['qualified_for_backtest'] is not False or plan['pnl_runs'] != 0
            or plan['fixed_candidates'] != list(CANDIDATES)):
        raise ValueError('fixed secondary inspection plan required')
    archive = ROOT / 'data/raw/secondary-history-2024-20261203-v1/original.zip'
    verified_bytes(archive, plan['archive_sha256'])
    cal_sha = '709da30dc5203d587975a55ffd10561b03ff60b63da48467dd8ed9641e006396'
    calendar = json.loads(verified_bytes(ROOT / plan['calendar'], cal_sha))
    sessions = [d for d in calendar['sessions'] if d.startswith('2024-')]
    index_path = ROOT / 'data/results/swing-source-snapshot-index-v9.json'
    index_sha = '72d15a6707675154adf598a0c36361d22f68d32bae6923af84336f76046d97f6'
    index = json.loads(verified_bytes(index_path, index_sha))
    now = datetime.now(timezone.utc).isoformat()
    primary = {}
    for spec in index:
        directory = (ROOT / spec['directory']).resolve()
        if not directory.is_relative_to(ROOT):
            raise ValueError('snapshot outside workspace')
        result = audit_jquants_range(directory, manifest_sha256=spec['manifest_sha256'],
                                     sessions=calendar['sessions'], as_of=now)
        for row in result['rows']:
            if row['date'] in sessions and row['status'] == 'raw_ohlcv_available':
                key = (row['symbol'], row['date'])
                if key in primary:
                    raise ValueError('duplicate primary price row')
                primary[key] = row
    candidates = {}; candidate_last_field = {}; source_days = set(); counters = Counter()
    with ZipFile(archive) as z:
        members = z.infolist()
        if len(members) > plan['max_archive_members'] or sum(m.file_size for m in members) > plan['max_total_uncompressed_bytes']:
            raise ValueError('archive exceeds fixed bounds')
        selected = [m for m in members if re.fullmatch(plan['selection_regex'], m.filename, re.I)]
        if len(selected) > plan['max_selected_members'] or any(m.file_size > plan['max_selected_file_bytes'] for m in selected):
            raise ValueError('selected files exceed fixed bounds')
        for member in selected:
            token = re.search(r'(24\d{4})\.txt$', member.filename, re.I).group(1)
            day = date.fromisoformat(f'20{token[:2]}-{token[2:4]}-{token[4:]}').isoformat()
            if day in source_days or day not in sessions:
                raise ValueError('duplicate or out-of-calendar source day')
            lines = z.read(member).decode('cp932').splitlines()
            if not lines or lines[0].split()[0] != day.replace('-', ''):
                raise ValueError('source file date mismatch')
            source_days.add(day)
            for line in lines[1:]:
                parts = line.split('\t')
                if not parts or parts[0] not in CANDIDATES:
                    continue
                if len(parts) < 7:
                    raise ValueError('incomplete secondary candidate row')
                key = (parts[0], day)
                if key in candidates:
                    raise ValueError('duplicate secondary candidate')
                try:
                    prices = [Decimal(x) for x in parts[2:6]]
                except InvalidOperation:
                    counters['invalid_prices'] += 1
                    continue
                if any(not x.is_finite() for x in prices) or not 0 < prices[2] <= min(prices[0], prices[3]) <= max(prices[0], prices[3]) <= prices[1]:
                    counters['invalid_prices'] += 1
                    continue
                candidates[key] = dict(zip(('open', 'high', 'low', 'close'), prices))
                candidate_last_field[key] = parts[6]
    price_matches = Counter(); price_differences = Counter(); differing_fields = Counter()
    volume_hypothesis_matches = Counter(); volume_hypothesis_differences = Counter()
    volume_hypothesis_invalid = Counter()
    for key, values in candidates.items():
        if key not in primary:
            continue
        differences = [field for field in values if values[field] != Decimal(str(primary[key]['ohlc'][field]))]
        if differences:
            price_differences[key[0]] += 1
            differing_fields.update(differences)
        else:
            price_matches[key[0]] += 1
        try:
            hypothetical = Decimal(candidate_last_field[key]) * 1000
            if not hypothetical.is_finite() or hypothetical < 0 or hypothetical != hypothetical.to_integral_value():
                raise InvalidOperation
        except InvalidOperation:
            volume_hypothesis_invalid[key[0]] += 1
        else:
            if hypothetical == primary[key]['volume']:
                volume_hypothesis_matches[key[0]] += 1
            else:
                volume_hypothesis_differences[key[0]] += 1
    march_manifest_path = ROOT / 'data/raw/manual-jpx-202403-extraction-v1/manifest.json'
    march_manifest = json.loads(verified_bytes(march_manifest_path,
        '8e8381ea0ac6119167cba30ed53abf8df997eb2727ddd245e3a5594ebad0c175'))
    verified_bytes(ROOT / march_manifest['source'], march_manifest['source_sha256'])
    march = json.loads(verified_bytes(march_manifest_path.parent / 'candidate-rows.json',
                                      march_manifest['candidate_rows_sha256']))['rows']
    if len(march) != 100 or march_manifest['all_rows_visually_checked'] is not False:
        raise ValueError('partial March reference required')
    march_match = Counter(); march_difference = Counter(); march_seen = set()
    for row in march:
        token = row['date']; day = date.fromisoformat(f'{token[:4]}-{token[4:6]}-{token[6:]}').isoformat()
        key = (row['code'][:4], day)
        if key in march_seen or key[0] not in CANDIDATES or not row['has_eight_prices']:
            raise ValueError('invalid March candidate')
        march_seen.add(key)
        if key not in candidates:
            continue
        values = [Decimal(x) for x in row['session_values']]
        expected = dict(zip(('open', 'high', 'low', 'close'),
                            (values[0], max(values[1], values[5]), min(values[2], values[6]), values[7])))
        if candidates[key] == expected:
            march_match[key[0]] += 1
        else:
            march_difference[key[0]] += 1
    result = dict(role='secondary_2024_quality_diagnostic_not_market_certification', as_of=now,
                  plan_sha256=plan_sha, archive_sha256=plan['archive_sha256'], calendar_sha256=cal_sha,
                  snapshot_index_sha256=index_sha, expected_sessions=len(sessions),
                  secondary_sessions=len(source_days), counts_by_symbol={s: sum(k[0] == s for k in candidates) for s in CANDIDATES},
                  primary_overlap_matches=dict(price_matches), primary_overlap_differences=dict(price_differences),
                  unconfirmed_last_field_times_1000_matches=dict(volume_hypothesis_matches),
                  unconfirmed_last_field_times_1000_differences=dict(volume_hypothesis_differences),
                  unconfirmed_last_field_times_1000_invalid=dict(volume_hypothesis_invalid),
                  jpx_march_candidate_matches=dict(march_match),
                  jpx_march_candidate_differences=dict(march_difference),
                  jpx_march_visually_checked_rows_in_original_manifest=7,
                  different_price_fields=dict(differing_fields), invalid_price_rows=counters['invalid_prices'],
                  volume_unit='unconfirmed', qualified_for_real_data=False, pnl_runs=0,
                  limitations=['Secondary source and historical revision time not authenticated',
                               'Last-field times 1000 is an exploratory hypothesis, not a verified unit; never used in trading',
                               'Volume units and coverage are unconfirmed and never used',
                               'Price agreement does not establish historical availability or execution'])
    out = ROOT / 'data/results/secondary-history-2024-diagnostic-2026-12-03-v3.json'
    with out.open('x') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
