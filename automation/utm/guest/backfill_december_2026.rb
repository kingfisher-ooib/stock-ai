#!/usr/bin/env ruby
# encoding: UTF-8
# frozen_string_literal: true

# Read-only historic collection for the already visible December 2026 sessions.
# Each date remains an independent five-symbol evidence bundle; a failure never
# substitutes a neighboring date and does not stop later dates from being tried.
require 'json'
require 'time'

ENV['TZ'] = 'Asia/Tokyo'
BRIDGE = '/Volumes/My Shared Files/utm-visitor-bridge'
DATES = %w[
  2026-12-01 2026-12-02 2026-12-03 2026-12-04
  2026-12-07 2026-12-09 2026-12-10 2026-12-11
  2026-12-14 2026-12-15 2026-12-16 2026-12-17
].freeze

abort 'BRIDGE_NOT_MOUNTED' unless File.file?(File.join(BRIDGE, 'tools-manifest.json'))
runner = File.join(BRIDGE, 'tools', 'automation', 'utm', 'guest', 'run_capture.rb')
abort 'RUNNER_MISSING' unless File.file?(runner)

result = {}
DATES.each do |day|
  started_at = Time.now.iso8601
  ok = system('/usr/bin/ruby', runner, '--bridge-root', BRIDGE, '--date', day)
  result[day] = {'started_at' => started_at, 'exit_status' => $?.exitstatus, 'captured' => ok}
  sleep 1
end
puts JSON.generate({'schema' => 'stock-ai-utm-december-backfill-1', 'dates' => result, 'orders' => 0,
                    'qualified_for_real_data' => false, 'finality' => 'UNVERIFIED'})
exit(result.values.all? { |item| item['captured'] } ? 0 : 2)
