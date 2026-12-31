/* Minimal file transcription CLI over tinyasr C API.
 * Usage: tinyasr-cli <model.tzf> <silero_vad.onnx> <lang> < pcm-f32le-16k-mono
 * Prints transcript text to stdout. Errors to stderr, nonzero exit. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "tinyasr.h"

static void print_json_texts(const char *json, int *printed) {
    if (!json) return;
    const char *p = json;
    while ((p = strstr(p, "\"text\"")) != NULL) {
        p += 6;
        while (*p == ' ' || *p == ':') p++;
        if (*p != '"') continue;
        p++;
        /* collect one string */
        size_t cap = 256, len = 0;
        char *buf = malloc(cap);
        while (*p && *p != '"') {
            unsigned char c = (unsigned char)*p;
            char tmp[8]; int tlen = 0;
            if (c == '\\' && p[1]) {
                p++;
                switch (*p) {
                    case 'n': tmp[tlen++] = '\n'; break;
                    case 't': tmp[tlen++] = '\t'; break;
                    case 'r': break;
                    case 'u': {
                        unsigned cp = 0;
                        for (int i = 1; i <= 4 && p[i]; i++) {
                            char h = p[i]; cp <<= 4;
                            cp += (h >= '0' && h <= '9') ? h - '0'
                                : (h >= 'a' && h <= 'f') ? h - 'a' + 10
                                : (h >= 'A' && h <= 'F') ? h - 'A' + 10 : 0;
                        }
                        p += 4;
                        if (cp < 0x80) tmp[tlen++] = (char)cp;
                        else if (cp < 0x800) {
                            tmp[tlen++] = 0xC0 | (cp >> 6);
                            tmp[tlen++] = 0x80 | (cp & 0x3F);
                        } else {
                            tmp[tlen++] = 0xE0 | (cp >> 12);
                            tmp[tlen++] = 0x80 | ((cp >> 6) & 0x3F);
                            tmp[tlen++] = 0x80 | (cp & 0x3F);
                        }
                        break;
                    }
                    default: tmp[tlen++] = *p; break;
                }
                p++;
            } else {
                tmp[tlen++] = (char)c;
                p++;
            }
            if (len + tlen + 1 > cap) { cap = (len + tlen + 1) * 2; buf = realloc(buf, cap); }
            memcpy(buf + len, tmp, tlen); len += tlen;
        }
        if (*p == '"') p++;
        buf[len] = 0;
        if (len) {
            if (*printed && buf[0] != '\n') putchar(' ');
            fputs(buf, stdout);
            *printed = 1;
        }
        free(buf);
    }
}

int main(int argc, char **argv) {
    if (argc != 4) {
        fprintf(stderr, "usage: %s <model.tzf> <vad.onnx> <lang>\n", argv[0]);
        return 2;
    }
    char err[512] = {0};
    tinyasr_models *m = tinyasr_load_file(argv[1], argv[2], err, sizeof err);
    if (!m) { fprintf(stderr, "tinyasr load failed: %s\n", err); return 1; }
    tinyasr_set_threads(m, 4);
    tinyasr_file *f = tinyasr_file_new(m, argv[3], 0, err, sizeof err);
    if (!f) {
        fprintf(stderr, "tinyasr language rejected: %s\n", err);
        tinyasr_free(m);
        return 1;
    }
    int printed = 0;
    float chunk[16000];
    size_t n;
    while ((n = fread(chunk, sizeof(float), 16000, stdin)) > 0) {
        tinyasr_file_push(f, chunk, n);
        const char *piece;
        while ((piece = tinyasr_file_next(f)) != NULL)
            print_json_texts(piece, &printed);
    }
    tinyasr_file_finish(f);
    const char *piece;
    while ((piece = tinyasr_file_next(f)) != NULL)
        print_json_texts(piece, &printed);
    if (printed) putchar('\n');
    tinyasr_file_free(f);
    tinyasr_free(m);
    return printed ? 0 : 3;
}
