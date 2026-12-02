cmake_minimum_required(VERSION 3.13)

# Boards in use are Pico 2 (RP2350). For a plain Pico (RP2040) change this to: pico
set(PICO_BOARD pico2 CACHE STRING "Board type")

include(pico_sdk_import.cmake)
project(vns_solo C CXX ASM)
pico_sdk_init()

add_compile_options(-Wall)
set(VGA_DIR ${CMAKE_CURRENT_LIST_DIR}/third_party/hunter_adams)
set(COMMON_DIR ${CMAKE_CURRENT_LIST_DIR}/common)

# Helper: plain target (no VGA). printf goes to USB serial; the hardware UARTs stay free for the A->B link.
function(vns_target name)
  add_executable(${name} ${ARGN})
  target_include_directories(${name} PRIVATE ${COMMON_DIR})
  target_link_libraries(${name} PRIVATE pico_stdlib hardware_uart hardware_gpio hardware_timer pico_multicore)
  pico_enable_stdio_usb(${name} 1)
  pico_enable_stdio_uart(${name} 0)
  pico_add_extra_outputs(${name})
endfunction()

# Helper: target that uses the Hunter Adams VGA driver (PIO + DMA).
function(vns_vga_target name)
  vns_target(${name} ${ARGN} ${VGA_DIR}/VGA/vga16_graphics_v3.c)
  target_include_directories(${name} PRIVATE ${VGA_DIR})
  pico_generate_pio_header(${name} ${VGA_DIR}/VGA/hsync.pio)
  pico_generate_pio_header(${name} ${VGA_DIR}/VGA/vsync.pio)
  pico_generate_pio_header(${name} ${VGA_DIR}/VGA/rgb.pio)
  target_link_libraries(${name} PRIVATE pico_divider pico_sync hardware_pio hardware_dma hardware_irq hardware_clocks hardware_pll hardware_adc)
endfunction()

# ---- Day 1 bring-up programs (build and flash these first) ----
vns_target(bringup_uart_tx  bringup/uart_tx.c)                  # flash on Pico A
vns_target(bringup_uart_rx  bringup/uart_rx.c)                  # flash on Pico B
vns_target(bringup_enc_a    bringup/encoder_test.c)             # Pico A encoder
vns_target(bringup_enc_b    bringup/encoder_test.c)             # Pico B encoders + button
target_compile_definitions(bringup_enc_a PRIVATE BOARD_A=1)
target_compile_definitions(bringup_enc_b PRIVATE BOARD_B=1)
vns_vga_target(bringup_vga  bringup/vga_test.c)                 # Pico B + VGA

# ---- Real firmware skeletons ----
vns_target(pico_a pico_a/pico_a.c)
target_compile_definitions(pico_a PRIVATE BOARD_A=1)
vns_vga_target(pico_b pico_b/pico_b.c)
target_compile_definitions(pico_b PRIVATE BOARD_B=1)
