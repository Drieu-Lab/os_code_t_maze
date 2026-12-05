/*
 * line_format.h - pure serial line builders + command-line accumulator.
 *
 * No Arduino dependency (only <stdio.h>/<stdint.h>/<stddef.h> and task_core.h),
 * so the exact bytes the firmware sends can be compiled and tested on a PC
 * (test/test_line_format.cpp). The .ino owns the actual write (writeLineOrDrop).
 *
 * Every line is "<ms>,<TYPE>,<payload...>\n" (../PROTOCOL.md). <ms> is a 32-bit
 * millis() value, so it can be up to 10 digits (UINT32_MAX = 4294967295, about
 * 49.7 days). Each *_LINE_CAP below fits its line's worst case at that width;
 * the host test checks every one. see docs/decisions/0247
 */
#ifndef LINE_FORMAT_H
#define LINE_FORMAT_H

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#include "task_core.h"

/* Buffer sizes (bytes, including the terminating NUL). */
static const int SL_LINE_CAP      = 24;  /* <ms>,S|L,<idx>,<state>               max 17 */
static const int TTL_LINE_CAP     = 40;  /* <ms>,TTL,TONE_OFF,1 (longest name)   max 26 */
static const int CUE_OFF_LINE_CAP = 24;  /* <ms>,CUE,OFF                         max 19 */
static const int SOL_LINE_CAP     = 40;  /* <ms>,REWARD,<port>,MANUAL,<dur>      max 38 (10-digit dur) */
static const int TXDROP_LINE_CAP  = 40;  /* <ms>,TXDROP,<n>                      max 29 */
static const int VERSION_LINE_CAP = 96;  /* <ms>,VERSION,<proto>,<sha>,<build>   fits a 40-char SHA */
static const int LOG_LINE_CAP     = 64;  /* core Log effects; worst case 63 (SESSION_SUMMARY) */

/* How many bytes of a snprintf'd line to write, or -1 to drop it. `n` is
 * snprintf()'s return for a `cap`-byte buffer. A line that did not fit
 * (n >= cap) is dropped WHOLE: writing the prefix would cut off its '\n' and
 * glue the next line onto it, losing both on the host. see docs/decisions/0247 */
inline int lineBytesToWrite(int n, int cap) {
  return (n < 0 || n >= cap) ? -1 : n;
}

/* ------------------------------ Line builders ----------------------------- */
/* Each returns snprintf()'s result: the full line length, which is >= cap when
 * the line did not fit. */

inline int fmtSL(char* buf, size_t cap, unsigned long ms, const char* type, int idx, int state) {
  return snprintf(buf, cap, "%lu,%s,%d,%d\n", ms, type, idx, state);
}

/* Firmware-clock twin of an Open Ephys TTL mark. see docs/decisions/0193 (S7) */
inline int fmtTTL(char* buf, size_t cap, unsigned long ms, const char* name) {
  return snprintf(buf, cap, "%lu,TTL,%s,1\n", ms, name);
}

inline int fmtCueOff(char* buf, size_t cap, unsigned long ms) {
  return snprintf(buf, cap, "%lu,CUE,OFF\n", ms);
}

/* Trailing <dur_ms> lets the host map the pulse to a volume. see docs/decisions/0019 */
inline int fmtSol(char* buf, size_t cap, unsigned long ms, int port, int sol, unsigned long dur) {
  return snprintf(buf, cap, "%lu,SOL,%d,%d,%lu\n", ms, port, sol, dur);
}

inline int fmtRewardManual(char* buf, size_t cap, unsigned long ms, int port, unsigned long dur) {
  return snprintf(buf, cap, "%lu,REWARD,%d,MANUAL,%lu\n", ms, port, dur);
}

inline int fmtTxDrop(char* buf, size_t cap, unsigned long ms, unsigned long dropped) {
  return snprintf(buf, cap, "%lu,TXDROP,%lu\n", ms, dropped);
}

inline int fmtVersion(char* buf, size_t cap, unsigned long ms, int proto,
                      const char* sha, const char* build) {
  return snprintf(buf, cap, "%lu,VERSION,%d,%s,%s\n", ms, proto, sha, build);
}

/* A core Log effect: <ms>,<type>[,<a>][,<b>][,<c>][,<detail>][,<tail>]. Fields
 * equal to FX_NONE (or an empty detail) are omitted. see docs/decisions/0019 */
inline int fmtLog(char* buf, size_t cap, unsigned long ms, const Effect& e) {
  const int c = (int)cap;
  int n = snprintf(buf, cap, "%lu,%s", ms, e.type);
  if (n < 0) return n;
  if (e.a != FX_NONE && n < c) n += snprintf(buf + n, cap - n, ",%ld", (long)e.a);
  if (e.b != FX_NONE && n < c) n += snprintf(buf + n, cap - n, ",%ld", (long)e.b);
  if (e.c != FX_NONE && n < c) n += snprintf(buf + n, cap - n, ",%ld", (long)e.c);
  if (e.detail && e.detail[0] && n < c) n += snprintf(buf + n, cap - n, ",%s", e.detail);
  if (e.tail != FX_NONE && n < c) n += snprintf(buf + n, cap - n, ",%ld", (long)e.tail);
  if (n < c) n += snprintf(buf + n, cap - n, "\n");
  return n;
}

/* --------------------------- Command accumulator -------------------------- */
/* Collects host command bytes into one line. Sized for the longest command,
 * the v10 AM cue "CUE_ON,RETURN,20000,100,AM" (26 chars). see docs/decisions/0046
 * A line longer than the buffer is discarded up to its '\n', so its tail is
 * never parsed as a fresh command. see docs/decisions/0247 */
static const uint8_t CMD_LINE_CAP = 32;

struct CmdLine {
  char    buf[CMD_LINE_CAP];
  uint8_t len;
  bool    discarding;   /* overflowed: ignore bytes until the next '\n' */
};

inline void cmdLineReset(CmdLine& c) {
  c.len = 0;
  c.discarding = false;
  c.buf[0] = '\0';
}

/* Feed one received byte. Returns true when c.buf holds a complete, non-empty,
 * NUL-terminated line (valid until the next feed). '\r' is ignored. */
inline bool cmdLineFeed(CmdLine& c, char ch) {
  if (ch == '\r') return false;
  if (ch == '\n') {
    bool ready = !c.discarding && c.len > 0;
    c.buf[c.len] = '\0';
    c.len = 0;
    c.discarding = false;
    return ready;
  }
  if (c.discarding) return false;
  if (c.len < CMD_LINE_CAP - 1) {
    c.buf[c.len++] = ch;
  } else {
    c.discarding = true;
  }
  return false;
}

#endif /* LINE_FORMAT_H */
