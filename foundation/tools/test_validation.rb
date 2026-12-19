#!/usr/bin/env ruby
# frozen_string_literal: true

require "minitest/autorun"
require "set"
require_relative "validation"

class FoundationValidationTest < Minitest::Test
  CATALOG_IDS = Set.new(%w[
    hakoniwa-core-pro
    hakoniwa-pdu-bridge-core
  ]).freeze

  def test_component_source_requires_only_a_full_commit
    check = lambda do |source|
      FoundationValidation.validate_requirements(
        {"hakoniwa-core-pro" => {"source" => source}},
        label: "recipe.yaml", catalog_ids: CATALOG_IDS
      )
    end
    assert_empty check.call({"revision" => "a" * 40})
    [nil, {}, {"revision" => "main"}, {"revision" => "a" * 39},
     {"revision" => "a" * 40, "url" => "other"}].each do |invalid|
      refute_empty check.call(invalid)
    end
  end

  def test_valid_requirements
    requirements = {
      "hakoniwa-core-pro" => {
        "version" => {
          "min" => "1.6.5"
        },
        "capabilities" => {
          "shared_memory" => true,
          "hako_cmd" => true
        },
        "build_limits" => {
          "asset_num" => {"min" => 16}
        }
      }
    }

    assert_empty FoundationValidation.validate_requirements(
      requirements,
      label: "recipe.yaml",
      catalog_ids: CATALOG_IDS
    )
  end

  def test_requirements_reject_invalid_minimum_version
    requirements = {
      "hakoniwa-core-pro" => {
        "version" => {"min" => "latest"}
      }
    }

    errors = FoundationValidation.validate_requirements(
      requirements,
      label: "recipe.yaml",
      catalog_ids: CATALOG_IDS
    )

    assert errors.any? { |error| error.include?("dotted numeric version") }
  end

  def test_requirements_reject_unknown_component_and_field
    requirements = {
      "unknown-component" => {
        "capabilities" => {"shared_memory" => true},
        "install_dir" => "/tmp/install"
      }
    }

    errors = FoundationValidation.validate_requirements(
      requirements,
      label: "recipe.yaml",
      catalog_ids: CATALOG_IDS
    )

    assert errors.any? { |error| error.include?("unknown component") }
    assert errors.any? { |error| error.include?("unknown fields: install_dir") }
  end

  def test_requirements_accept_false_capability_and_reject_invalid_limit
    requirements = {
      "hakoniwa-core-pro" => {
        "capabilities" => {"shared_memory" => false},
        "build_limits" => {"asset_num" => {"min" => 0}}
      }
    }

    errors = FoundationValidation.validate_requirements(
      requirements,
      label: "recipe.yaml",
      catalog_ids: CATALOG_IDS
    )

    refute errors.any? { |error| error.include?("shared_memory") }
    assert errors.any? { |error| error.include?("min must be a positive integer") }
  end

  def test_managed_workspace_requires_foundation_requirements
    errors = FoundationValidation.validate_workspace_contract(
      {"workspace" => {"mode" => "managed"}}, nil, label: "recipe.yaml"
    )
    assert errors.any? { |error| error.include?("managed Workspace Recipe") }
    assert errors.any? { |error| error.include?("do not bypass") }
  end

  def test_managed_workspace_accepts_non_empty_foundation_requirements
    errors = FoundationValidation.validate_workspace_contract(
      {"workspace" => {"mode" => "managed"}},
      {"hakoniwa-core-pro" => {"capabilities" => {"shared_memory" => true}}},
      label: "recipe.yaml"
    )
    assert_empty errors
  end

  def test_managed_workspace_accepts_explicit_python_only_foundation
    runtime_dependencies = {
      "python" => {
        "interpreter" => "work/foundation/install/python",
        "requirements" => "recipes/requirements/test.txt"
      }
    }
    execution_environment = {
      "workspace" => {"mode" => "managed"},
      "hakoniwa" => {"install_prefix" => "work/foundation/install"}
    }

    assert FoundationValidation.foundation_python_only_recipe?(runtime_dependencies)
    assert_empty FoundationValidation.validate_foundation_contract(
      {"mode" => "required", "reason" => "Uses Foundation Python."},
      {},
      execution_environment,
      runtime_dependencies,
      label: "recipe.yaml"
    )
    assert_empty FoundationValidation.validate_requirements(
      {},
      label: "recipe.yaml",
      catalog_ids: CATALOG_IDS,
      allow_empty: true
    )
    assert_empty FoundationValidation.validate_workspace_contract(
      execution_environment,
      {},
      runtime_dependencies,
      label: "recipe.yaml"
    )
    missing_contract = FoundationValidation.validate_foundation_contract(
      nil,
      {},
      execution_environment,
      runtime_dependencies,
      label: "recipe.yaml"
    )
    assert missing_contract.any? { |error| error.include?("classified by foundation_contract") }
  end

  def test_empty_foundation_requirements_reject_missing_python_only_declaration
    execution_environment = {
      "workspace" => {"mode" => "managed"},
      "hakoniwa" => {"install_prefix" => "work/foundation/install"}
    }
    invalid_runtime_dependencies = [
      nil,
      {"python" => {"requirements" => "recipes/requirements/test.txt"}},
      {"python" => {"interpreter" => "work/foundation/install/python"}},
      {
        "python" => {
          "interpreter" => ".venv",
          "requirements" => "recipes/requirements/test.txt"
        }
      }
    ]

    invalid_runtime_dependencies.each do |runtime_dependencies|
      contract_errors = FoundationValidation.validate_foundation_contract(
        {"mode" => "required", "reason" => "Uses Foundation Python."},
        {},
        execution_environment,
        runtime_dependencies,
        label: "recipe.yaml"
      )
      workspace_errors = FoundationValidation.validate_workspace_contract(
        execution_environment,
        {},
        runtime_dependencies,
        label: "recipe.yaml"
      )

      assert contract_errors.any? { |error| error.include?("Foundation-Python-only") }
      assert workspace_errors.any? { |error| error.include?("explicit empty mapping") }
    end
  end

  def test_python_only_foundation_rejects_core_runtime_signals
    errors = FoundationValidation.validate_foundation_contract(
      {"mode" => "required", "reason" => "Uses Foundation Python."},
      {},
      {
        "workspace" => {"mode" => "managed"},
        "shared_memory" => {"required" => true},
        "python" => {"hakopy_available" => "required-for-runtime"},
        "hakoniwa" => {
          "install_prefix" => "work/foundation/install",
          "hako_cmd_access" => "required"
        }
      },
      {
        "python" => {
          "interpreter" => "work/foundation/install/python",
          "requirements" => "recipes/requirements/test.txt"
        }
      },
      label: "recipe.yaml"
    )

    assert errors.any? { |error| error.include?("Foundation-Python-only Recipe conflicts") }
    assert errors.any? { |error| error.include?("shared_memory.required") }
    assert errors.any? { |error| error.include?("python.hakopy_available") }
    assert errors.any? { |error| error.include?("hakoniwa.hako_cmd_access") }
  end

  def test_legacy_recipe_can_omit_workspace_and_foundation_requirements
    assert_empty FoundationValidation.validate_workspace_contract(
      {"required_for" => "executable-demo"}, nil, label: "recipe.yaml"
    )
  end

  def test_required_foundation_contract_accepts_managed_recipe
    %w[3.12 3.13 3.14].each do |version|
      errors = FoundationValidation.validate_foundation_contract(
        {"mode" => "required", "reason" => "Uses Core shared memory and hakopy."},
        {"hakoniwa-core-pro" => {"capabilities" => {"python_binding" => true}}},
        {
          "workspace" => {"mode" => "managed"},
          "python" => {
            "environment" => "foundation-venv",
            "path" => "work/foundation/install/python",
            "version" => version,
            "hakopy_available" => true
          },
          "hakoniwa" => {"install_prefix" => "work/foundation/install"}
        },
        label: "recipe.yaml"
      )
      assert_empty errors
    end
  end

  def test_required_foundation_contract_rejects_missing_requirements
    errors = FoundationValidation.validate_foundation_contract(
      {"mode" => "required", "reason" => "Uses hakopy."}, nil,
      {"workspace" => {"mode" => "managed"}}, label: "recipe.yaml"
    )
    assert errors.any? { |error| error.include?("non-empty foundation_requirements") }
  end

  def test_required_foundation_contract_rejects_system_prefix
    errors = FoundationValidation.validate_foundation_contract(
      {"mode" => "required", "reason" => "Uses Core."},
      {"hakoniwa-core-pro" => {"capabilities" => {"shared_memory" => true}}},
      {
        "workspace" => {"mode" => "managed"},
        "hakoniwa" => {"install_prefix" => "/usr/local/hakoniwa"}
      },
      label: "recipe.yaml"
    )
    assert errors.any? { |error| error.include?("work/foundation/install") }
  end

  def test_hakopy_runtime_rejects_non_foundation_python_and_missing_core_binding
    errors = FoundationValidation.validate_foundation_contract(
      {"mode" => "required", "reason" => "Uses hakopy."},
      {"hakoniwa-core-pro" => {"capabilities" => {"shared_memory" => true}}},
      {
        "workspace" => {"mode" => "managed"},
        "python" => {
          "environment" => "venv",
          "path" => ".venv",
          "version" => "3.11",
          "hakopy_available" => true
        },
        "hakoniwa" => {"install_prefix" => "work/foundation/install"}
      },
      label: "recipe.yaml"
    )
    assert errors.any? { |error| error.include?("python.environment foundation-venv") }
    assert errors.any? { |error| error.include?("python.path work/foundation/install/python") }
    assert errors.any? { |error| error.include?("Python 3.12") }
    assert errors.any? { |error| error.include?("capability python_binding") }
  end

  def test_foundation_requirements_require_explicit_contract_classification
    errors = FoundationValidation.validate_foundation_contract(
      nil,
      {"hakoniwa-core-pro" => {"capabilities" => {"shared_memory" => true}}},
      {"workspace" => {"mode" => "managed"}},
      label: "recipe.yaml"
    )
    assert errors.any? { |error| error.include?("classified by foundation_contract") }
  end

  def test_foundation_runtime_signals_require_explicit_contract_classification
    errors = FoundationValidation.validate_foundation_contract(
      nil, nil,
      {"python" => {"hakopy_available" => "required-for-runtime"}},
      label: "recipe.yaml"
    )
    assert errors.any? { |error| error.include?("Foundation runtime signals require explicit foundation_contract") }
    assert errors.any? { |error| error.include?("python.hakopy_available") }
  end

  def test_not_required_foundation_contract_requires_reason_and_rejects_managed_workspace
    errors = FoundationValidation.validate_foundation_contract(
      {"mode" => "not_required", "reason" => ""}, nil,
      {"workspace" => {"mode" => "managed"}}, label: "recipe.yaml"
    )
    assert errors.any? { |error| error.include?("reason must be a non-empty string") }
    assert errors.any? { |error| error.include?("must not use a managed Workspace") }
  end

  def test_not_required_foundation_contract_rejects_hakopy_runtime_signal
    errors = FoundationValidation.validate_foundation_contract(
      {"mode" => "not_required", "reason" => "Setup only."}, nil,
      {"python" => {"hakopy_available" => "required-for-runtime"}},
      label: "recipe.yaml"
    )
    assert errors.any? { |error| error.include?("python.hakopy_available") }
  end

  def test_not_required_foundation_contract_rejects_foundation_python_dependency
    errors = FoundationValidation.validate_foundation_contract(
      {"mode" => "not_required", "reason" => "Uses another runtime."},
      nil,
      {},
      {
        "python" => {
          "interpreter" => "work/foundation/install/python",
          "requirements" => "recipes/requirements/test.txt"
        }
      },
      label: "recipe.yaml"
    )

    assert errors.any? { |error| error.include?("must not use Foundation Python") }
  end

  def test_foundation_usage_signals_detect_runtime_dependencies
    signals = FoundationValidation.foundation_usage_signals(
      {
        "shared_memory" => {"required" => true},
        "python" => {"hakopy_available" => true},
        "hakoniwa" => {"hako_cmd_access" => "required-for-demo"}
      }
    )
    assert_equal %w[shared_memory.required python.hakopy_available hakoniwa.hako_cmd_access], signals
  end

  def test_valid_receipt
    assert_empty FoundationValidation.validate_receipt(valid_receipt, label: "receipt.yaml")
  end

  def test_receipt_rejects_unknown_schema_version
    receipt = valid_receipt.merge("schema_version" => 2)

    errors = FoundationValidation.validate_receipt(receipt, label: "receipt.yaml")

    assert_includes errors, "receipt.yaml: schema_version must be 1"
  end

  def test_receipt_rejects_missing_field
    receipt = valid_receipt.dup
    receipt.delete("artifacts")

    errors = FoundationValidation.validate_receipt(receipt, label: "receipt.yaml")

    assert errors.any? { |error| error.include?("missing required fields: artifacts") }
  end

  def test_receipt_rejects_absolute_artifact_path
    receipt = valid_receipt
    receipt["artifacts"] = [{"path" => "/usr/local/lib/libhakoniwa.a", "kind" => "library"}]

    errors = FoundationValidation.validate_receipt(receipt, label: "receipt.yaml")

    assert errors.any? { |error| error.include?("relative install-prefix path") }
  end

  def test_receipt_accepts_soabi_python_binding_metadata
    receipt = valid_receipt.merge(
      "python" => {
        "binding_mode" => "soabi",
        "implementation" => "CPython",
        "executable" => "/usr/bin/python3.12",
        "version" => "3.12.10",
        "major" => 3,
        "minor" => 12,
        "soabi" => "cpython-312-test",
        "extension_suffix" => ".cpython-312-test.so",
        "artifact" => "share/hakoniwa/python/hakopy.cpython-312-test.so"
      }
    )

    assert_empty FoundationValidation.validate_receipt(receipt, label: "receipt.yaml")
  end

  def test_receipt_accepts_abi3_python_binding_metadata
    receipt = valid_receipt.merge(
      "python" => {
        "binding_mode" => "abi3",
        "implementation" => "CPython",
        "executable" => "/usr/bin/python3.14",
        "version" => "3.14.2",
        "major" => 3,
        "minor" => 14,
        "abi" => "abi3",
        "abi_floor" => "3.12",
        "extension_suffix" => ".abi3.so",
        "artifact" => "share/hakoniwa/python/hakopy.abi3.so"
      }
    )

    assert_empty FoundationValidation.validate_receipt(receipt, label: "receipt.yaml")
  end

  def test_receipt_accepts_old_soabi_metadata_without_binding_mode
    receipt = valid_receipt.merge(
      "python" => {
        "implementation" => "CPython",
        "executable" => "/usr/bin/python3.12",
        "version" => "3.12.10",
        "major" => 3,
        "minor" => 12,
        "soabi" => "cpython-312-test",
        "extension_suffix" => ".cpython-312-test.so",
        "artifact" => "share/hakoniwa/python/hakopy.cpython-312-test.so"
      }
    )

    assert_empty FoundationValidation.validate_receipt(receipt, label: "receipt.yaml")
  end

  def test_receipt_rejects_legacy_python_binding_metadata
    receipt = valid_receipt.merge(
      "python" => {
        "binding_mode" => "legacy",
        "implementation" => "CPython",
        "executable" => "python",
        "version" => "3.12.10",
        "major" => 3,
        "minor" => 12,
        "soabi" => "",
        "extension_suffix" => ".so",
        "artifact" => "/tmp/hakopy.so"
      }
    )

    errors = FoundationValidation.validate_receipt(receipt, label: "receipt.yaml")
    assert errors.any? { |error| error.include?("soabi must be a non-empty string") }
    assert errors.any? { |error| error.include?("relative install-prefix path") }
  end

  private

  def valid_receipt
    {
      "schema_version" => 1,
      "component" => {
        "id" => "hakoniwa-core-pro",
        "version" => "1.0.0",
        "source_revision" => "abc1234"
      },
      "platform" => {
        "os" => "macos",
        "architecture" => "arm64",
        "toolchain" => "apple-clang"
      },
      "install" => {"prefix" => "work/foundation/install"},
      "capabilities" => {"shared_memory" => true, "hako_cmd" => true},
      "build_limits" => {"asset_num" => 16},
      "dependencies" => {},
      "artifacts" => [
        {"path" => "bin/hako-cmd", "kind" => "executable"}
      ],
      "resolved_manifest" => "share/hakoniwa/receipts/resolved/hakoniwa-core-pro.yaml"
    }
  end
end
