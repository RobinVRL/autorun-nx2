#!/usr/bin/env python3
"""Materialize present-source preparation into pinned DXVK 3.1.1."""
import subprocess
from pathlib import Path
import sys

src = Path(sys.argv[1])
revision = "b1a1c99ab52b687cf950d62c88bc2fa316b41663"
def git(*args):
    return subprocess.check_output(["git", "-C", str(src), *args])
if git("rev-parse", "HEAD").decode().strip() != revision:
    raise SystemExit("NX2 DXVK source revision mismatch")

def patch(path, old, new):
    data = git("show", f"HEAD:{path}").decode()
    if data.count(old) != 1:
        raise RuntimeError(f"DXVK 3.1.1 anchor mismatch: {path}")
    updated = data.replace(old, new)
    target = src / path
    if target.read_bytes() != updated.encode():
        target.write_bytes(updated.encode())

# External rendering currently ends commands with suspend=true, which
# preserves deferred non-shared clears and non-default layouts. The D3D11
# blitter bypasses ordinary context image acquisition. Explicitly finish
# the render pass with suspend=false, which runs prepareShaderReadableImages
# (including pending clears and restoring layouts), before entering it.
patch("src/dxvk/dxvk_context.h",
      "    Rc<DxvkCommandList> beginExternalRendering();",
      "    void prepareNx2PresentSource();\n\n    Rc<DxvkCommandList> beginExternalRendering();")
patch("src/dxvk/dxvk_context.cpp",
      "  Rc<DxvkCommandList> DxvkContext::beginExternalRendering() {",
      """  void DxvkContext::prepareNx2PresentSource() {
    // Materialize deferred clears and resolves, and restore default
    // shader-readable image layouts before the external presentation blit.
    endCurrentPass(false);
    flushBarriers();
  }

  Rc<DxvkCommandList> DxvkContext::beginExternalRendering() {""")
patch("src/d3d11/d3d11_swapchain.cpp",
      "      auto contextObjects = ctx->beginExternalRendering();",
      """      // NX2: external blitter samples a regular D3D backbuffer;
      // do not carry lazy clears or suspended render passes into it.
      ctx->prepareNx2PresentSource();
      auto contextObjects = ctx->beginExternalRendering();""")
# Conservative defaults, overrideable by existing game configuration.
path = "src/dxvk/dxvk_options.cpp"
data = git("show", f"HEAD:{path}").decode()
for old, new in (
    ('config.getOption<int32_t> ("dxvk.numCompilerThreads",     0)',
     'config.getOption<int32_t> ("dxvk.numCompilerThreads",     1)'),
    ('config.getOption<Tristate>("dxvk.enableGraphicsPipelineLibrary", Tristate::Auto)',
     'config.getOption<Tristate>("dxvk.enableGraphicsPipelineLibrary", Tristate::False)'),
):
    if data.count(old) != 1:
        raise RuntimeError("DXVK pipeline default anchor mismatch")
    data = data.replace(old, new)
target = src / path
if target.read_bytes() != data.encode():
    target.write_bytes(data.encode())
print("NX2 DXVK 3.1.1 present-source and conservative pipeline defaults applied")
