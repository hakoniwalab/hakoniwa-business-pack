#!/usr/bin/env ruby
# frozen_string_literal: true

require "minitest/autorun"
require "fileutils"
require "open3"
require "rbconfig"
require "tmpdir"
require_relative "validate_recipes"

VALIDATOR = File.expand_path("validate_recipes.rb", __dir__)

def run_validator(*paths)
  Open3.capture3(RbConfig.ruby, VALIDATOR, *paths)
end

class ExecutionContextValidationTest < Minitest::Test
  def context
    {
      "location" => "host",
      "terminal" => "host-hako",
      "cwd" => "Business Pack root",
      "environment" => "Foundation Workspace (hako)"
    }
  end

  def test_legacy_and_contextual_steps_are_valid
    assert_empty validate_execution_contexts(
      { "steps" => [{ "command" => "python legacy.py" }] }, label: "test"
    )
    %w[host container].each do |location|
      [true, false].each do |transition|
        value = context.merge("location" => location, "shell_transition" => transition)
        %w[prerequisites steps].each do |section|
          assert_empty validate_execution_contexts(
            { section => [{ "execution_context" => value }] }, label: "test"
          )
        end
      end
    end
    assert_empty validate_execution_contexts(
      { "steps" => [{ "execution_context" => context }] }, label: "test"
    )
  end

  def test_invalid_context_reports_the_step_path
    invalid = [
      nil, {}, [], "host",
      context.merge("location" => "remote"),
      context.merge("terminal" => " "),
      context.merge("cwd" => 42),
      context.reject { |key, _| key == "environment" },
      context.merge("shell_transition" => "false"),
      context.merge("shell_transition" => 1),
      context.merge("working_directory" => ".")
    ]
    %w[prerequisites steps].each do |section|
      invalid.each do |value|
        errors = validate_execution_contexts(
          { section => [{ "execution_context" => value }] }, label: "test"
        )
        refute_empty errors, value.inspect
        assert errors.all? { |error| error.start_with?("test: demo.#{section}[0].execution_context") }
      end
    end
  end
end

class RecipePathValidationTest < Minitest::Test
  def test_no_arguments_still_validates_all_examples
    stdout, stderr, status = run_validator
    expected_count = Dir[File.join(ROOT, "recipes", "examples", "*.yaml")].length

    assert status.success?, stderr
    assert_equal "recipes valid: recipes=#{expected_count}, warnings=0\n", stdout
  end

  def test_external_recipe_path_is_validated_with_business_pack_rules
    Dir.mktmpdir("external-recipe") do |directory|
      source = File.join(ROOT, "recipes", "examples", "nova5-public-reference.yaml")
      external = File.join(directory, File.basename(source))
      FileUtils.cp(source, external)

      stdout, stderr, status = run_validator(external)

      assert status.success?, stderr
      assert_equal "recipes valid: recipes=1, warnings=0\n", stdout
    end
  end

  def test_invalid_external_recipe_reports_validation_error
    Dir.mktmpdir("external-recipe") do |directory|
      source = File.join(ROOT, "recipes", "examples", "nova5-public-reference.yaml")
      external = File.join(directory, File.basename(source))
      recipe = load_yaml_file(source)
      recipe.delete("title")
      File.write(external, YAML.dump(recipe))

      stdout, stderr, status = run_validator(external)

      refute status.success?
      assert_empty stdout
      assert_includes stderr, "missing required fields: title"
    end
  end

  def test_missing_recipe_path_is_an_error
    Dir.mktmpdir("external-recipe") do |directory|
      missing = File.join(directory, "missing.yaml")

      stdout, stderr, status = run_validator(missing)

      refute status.success?
      assert_empty stdout
      assert_includes stderr, "recipe path does not exist: #{missing}"
    end
  end
end
