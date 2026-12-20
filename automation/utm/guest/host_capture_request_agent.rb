#!/usr/bin/env ruby
# encoding: UTF-8
# frozen_string_literal: true

# Runs inside the guest Aqua session. It accepts only atomically-created,
# schema-checked request files and invokes the existing read-only collector.
require 'date'
require 'json'
require 'fileutils'
require 'open3'
require 'securerandom'
require 'time'

ENV['TZ'] = 'Asia/Tokyo'
BRIDGE = '/Volumes/My Shared Files/utm-visitor-bridge'
INBOX = File.join(BRIDGE, 'control', 'inbox')
RESULTS = File.join(BRIDGE, 'control', 'results')
HEALTH = File.join(BRIDGE, 'control', 'agent-health.json')
RUNNER = File.join(BRIDGE, 'tools', 'automation', 'utm', 'guest', 'run_capture.rb')

def write_health(value)
  temporary = "#{HEALTH}.writing-#{SecureRandom.hex(4)}"
  File.write(temporary, JSON.generate(value) + "\n")
  File.rename(temporary, HEALTH)
ensure
  File.delete(temporary) if defined?(temporary) && File.exist?(temporary)
end

def refresh_health
  _output, status = Open3.capture2e('/usr/bin/osascript', '-l', 'JavaScript', '-e',
                                    "const p=Application('System Events').processes.byName('MARKETSPEED'); p.exists() && p.windows().length >= 0")
  state = status.success? ? 'ACCESSIBILITY_READY' : 'ACCESSIBILITY_DENIED'
  write_health({'schema' => 'stock-ai-utm-agent-health-1', 'status' => state,
                'checked_at' => Time.now.iso8601, 'orders' => 0,
                'qualified_for_real_data' => false})
rescue StandardError
  write_health({'schema' => 'stock-ai-utm-agent-health-1',
                'status' => 'ACCESSIBILITY_CHECK_FAILED',
                'checked_at' => Time.now.iso8601, 'orders' => 0,
                'qualified_for_real_data' => false})
end

def write_result(id, value)
  FileUtils.mkdir_p(RESULTS)
  output = File.join(RESULTS, "#{id}.result.json")
  File.open(output, File::WRONLY | File::CREAT | File::EXCL, 0o644) do |file|
    file.write(JSON.generate(value))
    file.write("\n")
  end
rescue Errno::EEXIST
  # A result is immutable.  A restarted LaunchAgent must not overwrite a
  # forensic record from the first attempt.
  nil
end

def reject(path, reason)
  id = File.basename(path).sub(/\.json\z/, '').sub(/\.processing-[0-9a-f]+\z/, '')
  write_result(id, {'id' => id, 'accepted' => false, 'reason' => reason,
                    'orders' => 0, 'qualified_for_real_data' => false,
                    'completed_at' => Time.now.iso8601})
  File.delete(path) if File.exist?(path)
end

def recover_interrupted_requests
  Dir.children(INBOX).grep(/\.processing-[0-9a-f]+\z/).sort.each do |name|
    # The original request was atomically claimed, but the previous agent
    # disappeared before a terminal result was written.  Do not replay it:
    # replaying could open a second MARKETSPEED UI session.  Record it for an
    # explicit later retry by the host instead.
    reject(File.join(INBOX, name), 'REQUEST_INTERRUPTED_BEFORE_RESULT')
  end
end

FileUtils.mkdir_p(INBOX)
last_health_check = Time.at(0)
loop do
  if Time.now - last_health_check >= 60
    refresh_health
    last_health_check = Time.now
  end
  recover_interrupted_requests
  Dir.children(INBOX).grep(/\A[0-9]{8}T[0-9]{6}Z-[0-9]+\.json\z/).sort.each do |name|
    path = File.join(INBOX, name)
    processing = nil
    request = nil
    begin
      request = JSON.parse(File.read(path))
      raise 'REQUEST_SCHEMA_INVALID' unless request['schema'] == 'stock-ai-utm-capture-request-1'
      raise 'REQUEST_ID_INVALID' unless request['id'] == File.basename(name, '.json')
      raise 'REQUEST_DATE_INVALID' unless request['trade_date'].is_a?(String) &&
                                           request['trade_date'].match?(/\A20\d\d-\d\d-\d\d\z/)
      Date.iso8601(request['trade_date'])
      raise 'REQUEST_ORDERS_FORBIDDEN' unless request['orders'] == 0 &&
                                             request['qualified_for_real_data'] == false
      processing = "#{path}.processing-#{SecureRandom.hex(4)}"
      File.rename(path, processing)
      started_at = Time.now.iso8601
      runner_output, runner_status = Open3.capture2e('/usr/bin/ruby', RUNNER,
                                                       '--bridge-root', BRIDGE,
                                                       '--date', request['trade_date'])
      exit_status = runner_status.success? ? 0 : runner_status.exitstatus
      write_result(request['id'], {'id' => request['id'], 'accepted' => true,
                                   'exit_status' => exit_status, 'orders' => 0,
                                   'qualified_for_real_data' => false,
                                   'started_at' => started_at,
                                   'completed_at' => Time.now.iso8601,
                                   # Bounded runner output makes a failed
                                   # execution diagnosable without turning the
                                   # control ledger into an unbounded log.
                                   'runner_output' => runner_output.encode(
                                     Encoding::UTF_8, invalid: :replace,
                                     undef: :replace, replace: "�"
                                   ).byteslice(0, 2048)})
      File.delete(processing) if File.exist?(processing)
    rescue StandardError => error
      reject(processing || path, error.message) if File.exist?(processing || path)
    end
  end
  sleep 1
end
