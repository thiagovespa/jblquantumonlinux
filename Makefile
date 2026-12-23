# Compila o plugin do microfone. Precisa de librnnoise-dev.
CFLAGS ?= -O2 -g -Wall -Wextra
build/jblq610_mic.so: src/jblq610_mic.c
	mkdir -p build
	$(CC) $(CFLAGS) $(CPPFLAGS) -std=c11 -fPIC -fvisibility=hidden -shared -o $@ $< $(LDFLAGS) -lrnnoise -lm
clean:
	rm -rf build
.PHONY: clean
