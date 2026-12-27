/* Asks the firmware for the screen, as programs without a system do, and starts Linux with athrill-target-armv8a's boot.S. */
#define _start start_linux
#include "boot.S"
#undef _start

	.section .boot, "ax"
	.globl _start
_start:
	mrs	x5, mpidr_el1
	tst	x5, #3
	b.ne	start_linux
	ldr	x1, =0xfe00b880			/* the mailbox */
	ldr	w2, =picture + 0xc0000008	/* channel 8, properties */
	dsb	sy
	str	w2, [x1, #0x20]
1:	ldr	w3, [x1, #0x18]
	tbnz	w3, #30, 1b
	ldr	w3, [x1]
	b	start_linux
	.ltorg
	.balign	16
picture:
	.long	2f - picture, 0
	.long	0x48003, 8, 0, 1280, 720	/* size */
	.long	0x48004, 8, 0, 1280, 720	/* size with what is not seen */
	.long	0x48005, 4, 0, 32		/* bits of a pixel */
	.long	0x48006, 4, 0, 0		/* blue first */
	.long	0x40001, 8, 0, 4096, 0		/* memory */
	.long	0
2:
