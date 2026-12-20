#!/usr/bin/env ruby
# Experimental launchd entry point; captures only the current local date.
require 'date'
require 'time'

ENV['TZ'] = 'Asia/Tokyo'
bridge = '/Volumes/My Shared Files/utm-visitor-bridge'
now = Time.now
abort 'OUTSIDE_EXPERIMENT_WINDOW' unless (16..17).cover?(now.hour)
abort 'WEEKEND' if now.saturday? || now.sunday?
abort 'BRIDGE_NOT_MOUNTED' unless File.file?(File.join(bridge, 'tools-manifest.json'))
runner = File.join(bridge, 'tools', 'automation', 'utm', 'guest', 'run_capture.rb')
abort 'RUNNER_MISSING' unless File.file?(runner)
exec '/usr/bin/ruby', runner, '--bridge-root', bridge, '--date', now.strftime('%Y-%m-%d')
