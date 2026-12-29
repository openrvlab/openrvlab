ifeq ($(origin CC),default)
CC := riscv64-linux-gnu-gcc
endif
CFLAGS ?= -march=rv64gc -mabi=lp64d -O2 -Wall -Wextra -Werror
TARGET ?= jit_poc

.PHONY: all clean

all: $(TARGET)

$(TARGET): jit_poc.c
	$(CC) $(CFLAGS) -o $@ $<

clean:
	rm -f $(TARGET)
