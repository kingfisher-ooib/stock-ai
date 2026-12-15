"""Run the blocked market-research preflight; never execute a backtest."""
import argparse
import json
from pathlib import Path

from stock_ai.backtest.market_research_gate import preflight_or_record_failure

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('readiness','coverage','config','calendar','snapshot-index','warmup-index','rakuten-index','screen-index','period-aggregate','official-daily-price','official-volume-reconciliation','official-daily-stock-report','distribution','action','tick',
                 'manual-manifest','manual-price','fill-assumption','exit-policy','quantity-action-policy','dated-rule-policy',
                 'corporate-distribution-policy','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    for name in ('readiness-sha256','warmup-index-sha256','rakuten-index-sha256','screen-index-sha256','period-aggregate-sha256','official-daily-price-sha256','official-volume-reconciliation-sha256','official-daily-stock-report-sha256','distribution-sha256','action-sha256','tick-sha256',
                 'manual-manifest-sha256','manual-price-sha256','as-of','parent-id'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--fill-assumption-sha256',required=True)
    parser.add_argument('--exit-policy-sha256',required=True)
    parser.add_argument('--quantity-action-policy-sha256',required=True)
    parser.add_argument('--dated-rule-policy-sha256',required=True)
    parser.add_argument('--corporate-distribution-policy-sha256',required=True)
    a=parser.parse_args()
    result=preflight_or_record_failure(source_root=ROOT,readiness_path=a.readiness,
        readiness_sha256=a.readiness_sha256,coverage_path=a.coverage,config_path=a.config,
        calendar_path=a.calendar,snapshot_index_path=a.snapshot_index,warmup_index_path=a.warmup_index,
        warmup_index_sha256=a.warmup_index_sha256,distribution_path=a.distribution,distribution_sha256=a.distribution_sha256,
        rakuten_index_path=a.rakuten_index,rakuten_index_sha256=a.rakuten_index_sha256,
        screen_index_path=a.screen_index,screen_index_sha256=a.screen_index_sha256,
        period_aggregate_path=a.period_aggregate,period_aggregate_sha256=a.period_aggregate_sha256,
        official_daily_price_path=a.official_daily_price,
        official_daily_price_sha256=a.official_daily_price_sha256,
        official_volume_reconciliation_path=a.official_volume_reconciliation,
        official_volume_reconciliation_sha256=a.official_volume_reconciliation_sha256,
        official_daily_stock_report_path=a.official_daily_stock_report,
        official_daily_stock_report_sha256=a.official_daily_stock_report_sha256,
        action_path=a.action,action_sha256=a.action_sha256,tick_path=a.tick,tick_sha256=a.tick_sha256,
        manual_manifest_path=a.manual_manifest,manual_manifest_sha256=a.manual_manifest_sha256,
        manual_price_path=a.manual_price,manual_price_sha256=a.manual_price_sha256,
        fill_assumption_path=a.fill_assumption,fill_assumption_sha256=a.fill_assumption_sha256,
        exit_policy_path=a.exit_policy,exit_policy_sha256=a.exit_policy_sha256,
        quantity_action_policy_path=a.quantity_action_policy,
        quantity_action_policy_sha256=a.quantity_action_policy_sha256,
        dated_rule_policy_path=a.dated_rule_policy,
        dated_rule_policy_sha256=a.dated_rule_policy_sha256,
        corporate_distribution_policy_path=a.corporate_distribution_policy,
        corporate_distribution_policy_sha256=a.corporate_distribution_policy_sha256,
        as_of=a.as_of,parent_id=a.parent_id,output_path=a.output)
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
