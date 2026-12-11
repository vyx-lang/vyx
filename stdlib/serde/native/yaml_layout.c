#define YAML_DECLARE_STATIC
#include "../vendor/libyaml/yaml.h"
#include <stddef.h>

const size_t vyx_yaml_parser_size = sizeof(yaml_parser_t);
const size_t vyx_yaml_document_size = sizeof(yaml_document_t);

_Static_assert(offsetof(yaml_node_t, start_mark) - offsetof(yaml_node_t, data)
               == 4 * sizeof(size_t), "YAML node union layout");
