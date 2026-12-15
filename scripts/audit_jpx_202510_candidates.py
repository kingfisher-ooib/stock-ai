"""Compare candidate PDF-extracted prices with audited daily originals; no PnL."""
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path

from stock_ai.data.jquants_range import audit_jquants_range
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes

ROOT = Path(__file__).resolve().parents[1]


def main():
    extraction = ROOT / 'data/raw/manual-jpx-202510-extraction-v1'
    pdf_dir = ROOT / 'data/raw/manual-jpx-202510-v1'
    out = ROOT / 'data/results/jpx-202510-candidate-crosscheck-2026-12-03-v3.json'
    if out.exists():
        raise FileExistsError('select a new output version')
    boundary = datetime.now(timezone.utc).isoformat()
    manifest = json.loads((pdf_dir / 'manifest.json').read_bytes())
    pdf_sha = '66b56b6ac1d3c23c4ca939e8d85df7d4bb4eea62b46f4f6dafa7f2bedf5c32a4'
    raw = verified_bytes(pdf_dir / 'original.pdf', pdf_sha)
    if (manifest['sha256'] != pdf_sha or len(raw) != manifest['bytes']
            or timestamp(manifest['observed_at_utc']) > timestamp(boundary)
            or timestamp(manifest['registered_at_utc']) > timestamp(boundary)):
        raise ValueError('PDF original identity mismatch')
    audit_path = ROOT / 'data/results/jpx-20251024-price-audit-v1.json'
    audit_sha = '449c2e42fe6631f01aa342c2edf5b80f4236d17c62100e003255cb55b770f64d'
    visual = json.loads(verified_bytes(audit_path, audit_sha))
    if (visual['source_sha256'] != pdf_sha or len(visual['rows']) != len(CANDIDATES)
            or timestamp(visual['checked_at']) > timestamp(boundary)):
        raise ValueError('visually checked reference required')
    refs = {row['symbol']: row for row in visual['rows']}
    if set(refs) != set(CANDIDATES) or any(not r['visually_checked'] for r in refs.values()):
        raise ValueError('five visual checks required')
    cal_sha = '709da30dc5203d587975a55ffd10561b03ff60b63da48467dd8ed9641e006396'
    calendar = json.loads(verified_bytes(ROOT / 'data/results/multi-etf-full-calendar-audit-2026-11-21.json', cal_sha))
    idx_sha = 'efa42b7c466c6f9edaf976ae467a1cf3ac9430b225cb1f5211684d24d1d69b03'
    index = json.loads(verified_bytes(ROOT / 'data/results/swing-source-snapshot-index-v8.json', idx_sha))
    source = extraction / 'candidate-rows.json'
    source_raw = source.read_bytes()
    source_sha = hashlib.sha256(source_raw).hexdigest()
    candidates = json.loads(source_raw)['rows']
    extraction_sha = '440650c9d419b854440fcac09e2225585f1098eb5507c5f1ca17011268170cc3'
    extraction_record = json.loads(verified_bytes(extraction / 'manifest.json', extraction_sha))
    if (extraction_record['candidate_sha256'] != source_sha
            or extraction_record['original_sha256'] != pdf_sha
            or timestamp(extraction_record['recorded_at_utc']) > timestamp(boundary)):
        raise ValueError('extraction identity or observation timing mismatch')
    visual_sha = 'bc24a8aaf2be86028e8f1ba1ea9bb709ccf740527ec8eb7967a648f7af133e6f'
    extra_visual = json.loads(verified_bytes(extraction / 'visual-reference-20251001-31.json', visual_sha))
    if extraction_record['extra_visual_reference_sha256'] != visual_sha:
        raise ValueError('visual reference does not match extraction record')
    candidate_map = {(r['date'], r['code']): r for r in candidates}
    if (len(extra_visual) != 10 or len({(r['date'], r['code']) for r in extra_visual}) != 10
            or any((r['date'], r['code']) not in candidate_map
                   or r['page'] != candidate_map[(r['date'], r['code'])]['page']
                   or r['session_values'] != candidate_map[(r['date'], r['code'])]['session_values']
                   for r in extra_visual)):
        raise ValueError('candidate differs from additional visual reference')
    sessions = [day for day in calendar['sessions'] if day.startswith('2025-10-')]
    daily = {}
    for spec in index:
        directory = (ROOT / spec['directory']).resolve()
        if not directory.is_relative_to(ROOT):
            raise ValueError('daily source outside workspace')
        result = audit_jquants_range(directory, manifest_sha256=spec['manifest_sha256'],
                                    sessions=calendar['sessions'], as_of=boundary)
        for row in result['rows']:
            if row['date'] in sessions:
                key = row['symbol'], row['date']
                if key in daily:
                    raise ValueError('duplicate daily observation')
                daily[key] = row
    if len(candidates) != len(sessions) * len(CANDIDATES):
        raise ValueError('incomplete candidate extraction')
    seen = set(); counts = Counter(); mismatches = []
    for row in candidates:
        day = date.fromisoformat(f"{row['date'][:4]}-{row['date'][4:6]}-{row['date'][6:]}").isoformat()
        key = row['code'][:4], day
        if (key in seen or key not in daily or key[0] not in CANDIDATES
                or not row['has_eight_prices'] or type(row['page']) is not int or row['page'] < 1):
            raise ValueError('invalid PDF candidate row')
        seen.add(key)
        values = [Decimal(value) for value in row['session_values']]
        if len(values) != 8:
            raise ValueError('eight price values required')
        am, pm = values[:4], values[4:]
        for o, h, l, c in (am, pm):
            if not 0 < l <= min(o, c) <= max(o, c) <= h:
                raise ValueError('inconsistent intraday OHLC')
        derived = dict(zip(('open', 'high', 'low', 'close'),
                           (am[0], max(am[1], pm[1]), min(am[2], pm[2]), pm[3])))
        if day == '2025-10-24':
            ref = refs[key[0]]
            if ref['pdf_page_one_based'] != row['page'] or any(
                    derived[k] != Decimal(str(ref['daily_ohlc'][k])) for k in derived):
                raise ValueError('candidate differs from visual reference')
        if daily[key]['status'] != 'raw_ohlcv_available':
            raise ValueError('daily price missing or unverified no-trade')
        fields = [name for name in derived if derived[name] != Decimal(str(daily[key]['ohlc'][name]))]
        counts[key[0]] += 1
        if fields:
            mismatches.append(dict(symbol=key[0], date=day, pdf_page=row['page'], fields=fields))
    result = dict(role='candidate_pdf_price_comparison_not_daily_certification', as_of=boundary,
                  pdf_sha256=pdf_sha, extraction_sha256=source_sha, reference_sha256=audit_sha,
                  extraction_manifest_sha256=extraction_sha,
                  calendar_sha256=cal_sha, snapshot_index_sha256=idx_sha,
                  extractor_sha256=hashlib.sha256((extraction / 'extract.swift').read_bytes()).hexdigest(),
                  sessions=len(sessions), rows=len(seen), rows_by_symbol=dict(counts), mismatches=mismatches,
                  visually_verified_rows=15, extra_visual_reference_sha256=visual_sha,
                  qualified_for_real_data=False, pnl_runs=0,
                  limitations=['Only fifteen rows visually checked; remaining rows are candidates',
                               'The PDF does not contain volume',
                               'Original download time and historical availability are unconfirmed',
                               'No execution, trading calendar, corporate action or data completeness certification'])
    with out.open('x') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps(dict(rows=len(seen), mismatches=len(mismatches),
                          sha256=hashlib.sha256(out.read_bytes()).hexdigest())))


if __name__ == '__main__':
    main()
