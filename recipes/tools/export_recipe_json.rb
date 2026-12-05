#!/usr/bin/env ruby
# frozen_string_literal: true

require "date"
require "json"
require "yaml"
require_relative "recipe_extends"

unless ARGV.length == 1
  warn "usage: ruby recipes/tools/export_recipe_json.rb <recipe.yaml>"
  exit 2
end

path = File.expand_path(ARGV.fetch(0))
unless File.file?(path)
  warn "recipe not found: #{path}"
  exit 2
end

begin
  data = load_recipe_with_extends(path)
rescue RecipeExtendsError => e
  warn e.message
  exit 2
end

# Keep the subprocess protocol locale-independent. tools/recipe.py currently
# reads this JSON in text mode, so escaping non-ASCII characters guarantees the
# byte stream is valid under ASCII-compatible host codecs such as Windows cp932.
puts JSON.generate(data, ascii_only: true)
