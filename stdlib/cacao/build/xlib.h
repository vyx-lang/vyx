#pragma once
// Xlib defines macros that collide with Cacao enum constants and Vulkan-Hpp.
#include <X11/Xlib.h>
#undef None
#undef Success
#undef Always
#undef True
#undef False
#undef Bool
#undef Status
