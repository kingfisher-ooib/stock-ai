"""Static close-price comparison with fixed initial allocation, not a backtest."""
import argparse
import csv
import io
import json
from pathlib import Path
from stock_ai.data.official_inventory import verified_bytes
from stock_ai.data.price_cap_diagnostic import count_prices_above_initial_allocation

ROOT = Path(__file__).resolve().parents[1]
HASHES = {
    '1475': ['ec48bbba0c2a56ccfc2023fa0adb28bbc8e51ca4c6b921cc9185de69caf6c370','fa8a843ba2fbc562c1eb3b5e63b882643e3a382c33db86845b96ba1428c8b876'],
    '1306': ['c9e1c62020d28cad768a89b0606588254382962892614b2468c835bf9ecd972c','3a0be977d32c8e46b9c029af2632b27d918b71f27ac63d9e177cc6290678cb90'],
    '1321': ['0f4cccb749d9413ffbc5f9ebbd7cfbb227c8cdc3f6f6bef7180b775d985c80bb','23c1fe5299c096944e73d7ac04aa0d7d0202ba14abbd8848fc303ed2cf78d4a0'],
    '1346': ['e7ceda979130f82cd2ef1b99fbce052fad1bcf21f2b90199bab2e86cadd918c1','d935644cc099ee3fcfc721e94cae9de29ffa0a2a14e2fff29ca9b2ad85a3bd59'],
    '2558': ['4a07cb6cb78d63af338e075bafe2713d8e2525f911d575723712094a129f42f8','c19aee618dbc6ed9d944d79fa4d942ec6e2f63bf65c6c643a76bd70d27948a07'],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    results = []
    for symbol, hashes in HASHES.items():
        for version, sha in enumerate(hashes, start=1):
            raw = verified_bytes(ROOT / f'data/raw/manual-rakuten-{symbol}-20261203-v{version}/original.csv', sha)
            rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
            dates = [r['日付'].replace('/', '-') for r in rows]
            if not dates or len(dates) != len(set(dates)):
                raise ValueError('duplicate or empty price series')
            prices = [r['終値'].replace(',', '') for r in rows]
            results.append(dict(symbol=symbol, start=min(dates), end=max(dates), raw_sha256=sha,
                                **count_prices_above_initial_allocation(prices)))
    result = {'role':'static_price_level_diagnostic_not_trading_or_strategy_evaluation',
              'limitations':['Fixed initial cash only; actual portfolio equity changes',
                             'Close is not a next-session fill; board lots, costs and corporate actions are not modeled',
                             'Dates use user-supplied source and are not independently certified'],
              'results':results, 'qualified_for_real_data':False, 'pnl_runs':0}
    with args.output.open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    for item in results:
        print(item['symbol'], item['start'], item['end'], item['close_above_allocation'], '/', item['observations'])


if __name__ == '__main__':
    main()
