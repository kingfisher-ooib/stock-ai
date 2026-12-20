#!/usr/bin/env ruby
require 'time'
ENV['TZ'] = 'Asia/Tokyo'
now = Time.now
abort 'OUTSIDE_ONE_SHOT_WINDOW' unless now.strftime('%Y-%m-%d') == '2026-12-20' && now.hour == 9 && (30..40).cover?(now.min)
bridge = '/Volumes/My Shared Files/utm-visitor-bridge'
abort 'BRIDGE_NOT_MOUNTED' unless File.file?(File.join(bridge, 'tools-manifest.json'))
exec '/usr/bin/ruby', File.join(bridge, 'tools/automation/utm/guest/run_capture.rb'), '--bridge-root', bridge, '--date', '2024-01-04'
