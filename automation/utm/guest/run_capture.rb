#!/usr/bin/env ruby
# encoding: UTF-8
# frozen_string_literal: true

# Isolated UTM guest runner. It uses only macOS-bundled Ruby/JXA and publishes
# READY.json last. It never opens or references an order control.
require 'csv'
require 'date'
require 'digest'
require 'fileutils'
require 'json'
require 'open3'
require 'securerandom'
require 'time'
require 'timeout'
require 'tempfile'

ENV['TZ'] = 'Asia/Tokyo'
SYMBOLS = %w[1475 1306 1321 1346 2558].freeze
DEFAULT_BRIDGE = '/Volumes/My Shared Files/utm-visitor-bridge'
MAX_NETWORK_RETRIES = 3
# The visitor UI can take longer than the earlier 30-second budget merely to
# expose a populated AX table.  This is not a network failure; keep the
# bounded deadline, but allow one complete table refresh before recovery.
# The UTM guest's AX server can take tens of seconds to answer even the
# bounded visitor-state probe while a time-series table is visible.  Treat a
# slow response as a bounded wait, not as evidence that the visitor session
# failed.  This is still separate from the per-symbol export allowance.
PROBE_TIMEOUT_SECONDS = 90
CAPTURE_TIMEOUT_SECONDS = 90

def fail!(code)
  raise RuntimeError, code
end

def digest(path)
  Digest::SHA256.file(path).hexdigest
end

def save_new(path, value)
  # Accessibility errors can contain invalid external encodings. They are
  # evidence, not a reason to leave an empty observation file. Normalize text
  # and publish only a complete file from the same directory.
  payload = JSON.pretty_generate(json_safe(value)) + "\n"
  temporary = "#{path}.writing-#{SecureRandom.hex(8)}"
  File.open(temporary, File::WRONLY | File::CREAT | File::EXCL, 0o644) do |file|
    file.write(payload)
    file.flush
    file.fsync
  end
  File.rename(temporary, path)
ensure
  File.delete(temporary) if defined?(temporary) && File.exist?(temporary)
end

def json_safe(value)
  case value
  when Hash
    value.to_h { |key, item| [json_safe(key).to_s, json_safe(item)] }
  when Array
    value.map { |item| json_safe(item) }
  when String
    value.encode(Encoding::UTF_8, invalid: :replace, undef: :replace,
                 replace: "�")
  else
    value
  end
end

def locked?
  output, status = Open3.capture2('/usr/sbin/ioreg', '-n', 'Root', '-d1')
  fail!('SCREEN_LOCK_STATE_UNKNOWN') unless status.success?
  return true if output.include?('"IOConsoleLocked" = Yes')
  return false if output.include?('"IOConsoleLocked" = No')

  fail!('SCREEN_LOCK_STATE_UNKNOWN')
end

def run_command(*command, timeout: 60)
  Tempfile.create('utm-stdout') do |out|
    Tempfile.create('utm-stderr') do |err|
      # Keep osascript and any helper it forks in a dedicated process group.
      # A hung accessibility query must not survive its deadline and block the
      # next scheduled capture indefinitely.
      pid = Process.spawn(*command, out: out, err: err, pgroup: true)
      deadline = Process.clock_gettime(Process::CLOCK_MONOTONIC) + timeout
      loop do
        result = Process.waitpid2(pid, Process::WNOHANG)
        if result
          out.rewind
          err.rewind
          stdout = out.read
          stderr = err.read
          fail!(stderr.strip.empty? ? "COMMAND_FAILED_#{command.first}" : stderr.strip) unless result[1].success?
          return stdout
        end
        if Process.clock_gettime(Process::CLOCK_MONOTONIC) >= deadline
          Process.kill('TERM', -pid) rescue Errno::ESRCH
          sleep 0.2
          Process.kill('KILL', -pid) rescue Errno::ESRCH
          Process.waitpid(pid) rescue Errno::ECHILD
          fail!("COMMAND_TIMEOUT_#{command.first}")
        end
        sleep 0.1
      end
    end
  end
end

def wait_for_window(attempts: 6)
  probe = <<~JXA
    const p=Application('System Events').processes.byName('MARKETSPEED');
    p.exists() && p.windows().length > 0
  JXA
  last_error = nil
  attempts.times do
    begin
      output = run_command('/usr/bin/osascript', '-l', 'JavaScript', '-e', probe, timeout: 5)
      return if output.strip == 'true'
    rescue StandardError => error
      # A missing automation grant can leave osascript waiting indefinitely.
      # Preserve the concrete final error and fail closed rather than hanging a
      # scheduled collection run.
      last_error = error.message
    end
    sleep 0.5
  end
  suffix = last_error ? ": #{last_error}" : ''
  fail!("MARKETSPEED_WINDOW_START_TIMEOUT#{suffix}")
end

def numeric(value)
  Float(value.to_s.delete(','))
rescue ArgumentError
  fail!('OHLCV_NOT_NUMERIC')
end

def validate_rows!(rows, trade_date)
  matching = rows.select { |row| row[0] == trade_date.tr('-', '/') }
  fail!('TRADE_DATE_ROW_COUNT_NOT_ONE') unless matching.length == 1
  row = matching.first
  fail!('OHLCV_ROW_TOO_SHORT') if row.length < 7
  open_price, high, low, close = row[1, 4].map { |value| numeric(value) }
  volume = numeric(row[6])
  values = [open_price, high, low, close, volume]
  fail!('OHLCV_NOT_FINITE') unless values.all?(&:finite?)
  fail!('OHLC_PRICE_RANGE_INVALID') unless values.first(4).all?(&:positive?) &&
                                            low <= [open_price, close].min &&
                                            [open_price, close].max <= high
  fail!('VOLUME_INVALID') unless volume >= 0 && volume == volume.to_i
  [open_price, high, low, close, volume].map(&:to_s)
end

def read_utf8_source(path)
  source = File.binread(path).force_encoding(Encoding::UTF_8)
  fail!('JXA_SOURCE_NOT_UTF8') unless source.valid_encoding?
  source
end

def build_driver(tools, run)
  source = read_utf8_source(File.join(tools, 'scripts/marketspeed_ui_export.jxa'))
  marker = "\nfunction run(argv) {"
  fail!('DRIVER_SOURCE_CHANGED') unless source.include?(marker)
  prefix = source.split(marker, 2).first
  driver = File.join(run, 'visitor-driver.jxa')
  probe = read_utf8_source(File.join(tools, 'scripts/marketspeed_visitor_probe.jxa'))
  File.write(driver, prefix + "\n" + probe)
  driver
end

def capture(bridge, trade_date)
  tools = File.join(bridge, 'tools')
  output = File.join(bridge, 'out')
  fail!('BRIDGE_ROOT_NOT_MOUNTED') unless File.file?(File.join(bridge, 'tools-manifest.json'))
  FileUtils.mkdir_p(output)
  run_id = Time.now.strftime('%Y%m%dT%H%M%S') + '-' + SecureRandom.hex(16)
  run = File.join(output, run_id)
  Dir.mkdir(run)
  driver = build_driver(tools, run)
  record = {
    'started_at' => Time.now.iso8601,
    'trade_date' => trade_date,
    'symbols' => [],
    'qualified_for_real_data' => false,
    'finality' => 'UNVERIFIED',
    'orders' => 0,
    'classification' => 'D',
    'guest_runtime' => 'macos_bundled_ruby_jxa'
  }
  sources = %w[marketspeed_visitor_probe.jxa marketspeed_ui_export.jxa]
  record['experiment_sources'] = sources.to_h do |name|
    [name, digest(File.join(tools, 'scripts', name))]
  end
  begin
    fail!('SCREEN_LOCKED') if locked?
    run_command('/usr/bin/open', '-a', 'MARKETSPEED', timeout: 15)
    wait_for_window
    # Probe only confirms the bounded visitor-state predicate. In the UTM
    # guest a direct AX request can itself be delayed by the market table, so
    # allow the same bounded window as a capture rather than misclassifying a
    # responsive-but-slow visitor session as a failed experiment.
    run_command('/usr/bin/osascript', '-l', 'JavaScript', driver, 'probe',
                timeout: PROBE_TIMEOUT_SECONDS)
    SYMBOLS.each do |symbol|
      fail!('SCREEN_LOCKED_DURING_CAPTURE') if locked?
      item = {'symbol' => symbol, 'started_at' => Time.now.iso8601, 'status' => 'FAILED'}
      begin
        filename = "visitor-#{SecureRandom.hex(16)}-#{symbol}.csv"
        network_retries = 0
        response = nil
        loop do
          begin
            response = run_command('/usr/bin/osascript', '-l', 'JavaScript', driver,
                                   'export', symbol, trade_date.tr('-', '/'), filename,
                                   timeout: CAPTURE_TIMEOUT_SECONDS)
            break
          rescue StandardError => capture_error
            fail!(capture_error.message) if network_retries >= MAX_NETWORK_RETRIES
            begin
              run_command('/usr/bin/osascript', '-l', 'JavaScript', driver, 'recover', timeout: 30)
            rescue StandardError => recovery_error
              fail!("#{capture_error.message}; RECOVERY_FAILED: #{recovery_error.message}")
            end
            network_retries += 1
          end
        end
        item['network_retries'] = network_retries
        item['reconnected'] = true if network_retries.positive?
        payload = JSON.parse(response)
        fail!('SYMBOL_MISMATCH') unless payload['symbol'] == symbol
        save_new(File.join(run, "#{symbol}-ui-capture.json"), payload)
        if payload['status'] == 'VISITOR_AX_CAPTURED'
          rows = payload.fetch('rows').map { |row| row.first(7) }
          raw = CSV.generate do |csv|
            csv << %w[日付 始値 高値 安値 終値 前日比 出来高]
            rows.each { |row| csv << row }
          end.encode('UTF-8')
          item['output_method'] = 'accessibility_table_normalized_csv'
        elsif payload['status'] == 'VISITOR_EXPORTED'
          raw = File.binread(File.join(Dir.home, 'Downloads', filename))
          item['output_method'] = 'native_share_csv'
          fail!('VISITOR_NATIVE_EXPORT_NOT_ALLOWED_FOR_IMPORT')
        else
          fail!('UNKNOWN_CAPTURE_STATUS')
        end
        parsed_rows = CSV.parse(raw, headers: true).map(&:fields)
        item['ohlcv'] = validate_rows!(parsed_rows, trade_date)
        path = File.join(run, filename)
        File.open(path, File::WRONLY | File::CREAT | File::EXCL, 0o644) { |file| file.write(raw) }
        item.merge!('status' => 'CAPTURED', 'file' => filename,
                    'sha256' => digest(path), 'completed_at' => Time.now.iso8601)
      rescue StandardError => error
        item['error'] = error.message
      end
      record['symbols'] << item
      save_new(File.join(run, "#{symbol}-result.json"), item)
      break unless item['status'] == 'CAPTURED'
    end
  rescue StandardError => error
    record['stop_reason'] = error.message
  end
  record['completed_at'] = Time.now.iso8601
  record['all_captured'] = record['symbols'].length == SYMBOLS.length &&
                           record['symbols'].all? { |item| item['status'] == 'CAPTURED' }
  save_new(File.join(run, 'observation.json'), record)
  unless record['all_captured']
    reason = record['stop_reason'] || record['symbols'].reverse.find { |item| item['error'] }&.fetch('error') ||
             'capture incomplete'
    File.write(File.join(run, 'GUEST_FAILURE.txt'), "#{reason}\n")
    puts run
    return 2
  end
  files = Dir.children(run).sort.to_h do |name|
    path = File.join(run, name)
    fail!('CAPTURE_ENTRY_UNSAFE') unless File.file?(path) && !File.symlink?(path)
    [name, {'bytes' => File.size(path), 'sha256' => digest(path)}]
  end
  ready = {
    'schema' => 'stock-ai-marketspeed-utm-ready-1',
    'trade_date' => trade_date,
    'run_id' => run_id,
    'files' => files,
    'all_captured' => true,
    'qualified_for_real_data' => false,
    'finality' => 'UNVERIFIED',
    'orders' => 0
  }
  save_new(File.join(run, 'READY.json'), ready)
  puts run
  0
end

bridge = DEFAULT_BRIDGE
trade_date = nil
arguments = ARGV.dup
until arguments.empty?
  case arguments.shift
  when '--bridge-root' then bridge = arguments.shift || fail!('BRIDGE_ROOT_REQUIRED')
  when '--date' then trade_date = arguments.shift || fail!('DATE_REQUIRED')
  else fail!('UNKNOWN_ARGUMENT')
  end
end
Date.iso8601(trade_date || fail!('DATE_REQUIRED'))
fail!('FUTURE_DATE_FORBIDDEN') if Date.iso8601(trade_date) > Date.today
exit capture(File.expand_path(bridge), trade_date)
