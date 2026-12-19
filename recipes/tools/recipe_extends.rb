# frozen_string_literal: true

# `extends`: a Recipe that takes everything it does not write from another
# Recipe (recipes/README.md, "Extending A Recipe").
#
# - The value is a path relative to the extending Recipe file.
# - Top-level sections are replaced whole: a section the extending Recipe
#   writes replaces the base's section of that name; nothing is merged inside.
# - One level only: the base must not extend another Recipe.
# - The loaded Recipe carries `extends` as the base's absolute path, so tools
#   resolve repository-relative paths from the base Recipe's repository.

class RecipeExtendsError < StandardError; end

# Psych keeps only the last occurrence when converting a mapping to a Hash.
# Check Foundation keys on the syntax tree before either Recipe is merged.
def check_foundation_keys(node, path, root: true)
  return unless node.is_a?(Psych::Nodes::Mapping)

  seen = {}
  node.children.each_slice(2) do |key, value|
    next if root && (!key.scalar? || key.value != "foundation_requirements")

    raise RecipeExtendsError, "#{path}: expected scalar Foundation key" unless key.scalar?
    if seen.key?(key.value)
      raise RecipeExtendsError, "#{path}: duplicate Foundation key #{key.value} at line #{key.start_line + 1}"
    end
    seen[key.value] = true
    check_foundation_keys(value, path, root: false)
  end
end

def load_recipe_yaml(path)
  document = YAML.parse_file(path)
  check_foundation_keys(document.root, path) if document
  YAML.load_file(path, permitted_classes: [Date])
rescue ArgumentError
  # Older Psych (e.g. macOS system Ruby) does not accept permitted_classes.
  YAML.load_file(path)
end

def load_recipe_with_extends(path)
  data = load_recipe_yaml(path)
  raise RecipeExtendsError, "recipe root must be a mapping: #{path}" unless data.is_a?(Hash)
  return data unless data.key?("extends")

  reference = data["extends"]
  unless reference.is_a?(String) && !reference.strip.empty?
    raise RecipeExtendsError, "#{path}: extends must be a path to a Recipe"
  end
  if reference.start_with?("/", "~") || reference.match?(/\A[A-Za-z]:[\\\/]/)
    raise RecipeExtendsError, "#{path}: extends must be relative to the Recipe file: #{reference}"
  end

  base_path = File.expand_path(reference, File.dirname(File.expand_path(path)))
  raise RecipeExtendsError, "#{path}: extended Recipe not found: #{base_path}" unless File.file?(base_path)

  base = load_recipe_yaml(base_path)
  raise RecipeExtendsError, "#{path}: extended Recipe root must be a mapping: #{base_path}" unless base.is_a?(Hash)
  if base.key?("extends")
    raise RecipeExtendsError, "#{path}: extended Recipe extends another Recipe (one level only): #{base_path}"
  end

  base.merge(data).merge("extends" => base_path)
end
