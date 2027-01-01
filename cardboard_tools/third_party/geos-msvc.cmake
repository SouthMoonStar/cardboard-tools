# SPDX-License-Identifier: GPL-3.0-or-later
# Avoid the invalid empty-tree lookup seen with MSVC 19.52 /O2.
# Keep optimizations enabled for all other translation units.
if(MSVC AND EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/src/index/kdtree/KdTree.cpp")
  set_property(SOURCE src/index/kdtree/KdTree.cpp APPEND PROPERTY COMPILE_OPTIONS "/Od")
endif()
