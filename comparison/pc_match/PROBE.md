# Provider acceptance on 27 December 2026 UTC

On the RTX 3080 Laptop GPU (NVIDIA Linux 620.85.02), both vendor workers
completed the eight-frame 640×360 → 1280×720 rotated-grid chart. A fresh
process repeated every RGBA byte. For the last picture, chart MAE in 8-bit
codes and worst flat-patch MAE were

| Arm | Declared displacement | Inverted labels | Worst patch | SHA-256 of all eight frames |
|---|---:|---:|---:|---|
| NGX DLSS SR 310.9.16 | 5.105 | 10.431 | 0.000 | `5472c3a7f55a4f3dc8b70085913ba4a1c08e5b144a7d1cbf26c3d1063401121b` |
| FSR 4.1.1 INT8 compatibility | 2.747 | 14.819 | 0.236 | `dc30ba64f987fcf3dae7c8e5ff1c106aabbb7deecf3a483ea25d845b1834411a` |

The chart target is a single sample at display resolution. Use it only to
catch an inverted convention, color transfer error, missing dispatch or
unrepeatable process. The Zero compositor reached its first accumulator
dispatch at index 7. Use a longer trajectory for quality measurements.

The DLSS library mapped into the running process was
`libnvidia-ngx-dlss.so.310.9.16`, SHA-256
`30982c937afed85c96b8d313323de9a650a2eec6de1bb0f714b21750f4ce98f6`.
The INT8 library SHA-256 was
`9b9a775933388009a81464cd1de43a853d5964e04337ba3c2e98d4f69bf27c4a`.
The upstream ELF verifier matched all 618 payloads including 614 SPIR-V
payloads and no Windows entries. The runtime selected
`0xf5a5ca1f01001001`, traced 12 model passes in each of the three logged
dispatches, and used sRGB endpoints. Rebuilding from the same pinned assets
retained the ELF hash.

A separate eight-frame smoke test repeated identically with Khronos
validation 1.4.370 enabled, checked via loader layer logs, with no reported
Vulkan errors. Older validation 1.3.284 failed on the NGX private CUDA
module path and did not recognize KHR compute derivatives. Use a current
layer for validation, and leave it out of timing runs.
