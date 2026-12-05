/*
 * test_line_format.cpp - host (PC) unit tests for the serial line builders and
 * the command accumulator in line_format.h.
 *
 * Guards the 2 h 46 min 40 s bug: logTTL's old 24-byte buffer could not hold an
 * 8-digit timestamp, and the truncated TONE_OFF line lost its '\n', gluing the
 * next line onto it. Every line here must fit its buffer at the largest 32-bit
 * millis() value (UINT32_MAX, 10 digits). see docs/decisions/0247
 *
 * Build & run (from this directory):
 *     g++ -std=c++11 -I.. test_line_format.cpp -o test_line_format
 *     ./test_line_format          (Windows: test_line_format.exe)
 *
 * Exit code 0 and "ALL TESTS PASSED" on success; assert() aborts on failure.
 */

#include "../line_format.h"

#include <cassert>
#include <cstdio>
#include <cstring>

static const unsigned long MS_MAX = 4294967295UL;   /* UINT32_MAX: 10 digits */
static const int32_t I32_WIDEST = -2147483647;       /* widest non-sentinel int32 (11 chars) */

/* A builder's output is a complete line: it fit, ends in '\n', and the buffer
 * holds exactly n bytes. */
static void assertFits(const char* buf, int cap, int n) {
  assert(n > 0);
  assert(lineBytesToWrite(n, cap) == n);
  assert((int)strlen(buf) == n);
  assert(buf[n - 1] == '\n');
}

/* ------------------------------- tests ---------------------------------- */
static void test_lineBytesToWrite() {
  assert(lineBytesToWrite(10, 24) == 10);
  assert(lineBytesToWrite(23, 24) == 23);
  assert(lineBytesToWrite(24, 24) == -1);   /* needed 25 bytes with NUL: drop, never a prefix */
  assert(lineBytesToWrite(40, 24) == -1);
  assert(lineBytesToWrite(-1, 24) == -1);
  printf("  lineBytesToWrite ok\n");
}

static void test_tone_off_boundary() {
  char buf[TTL_LINE_CAP];
  int n = fmtTTL(buf, sizeof(buf), 9999999UL, "TONE_OFF");
  assertFits(buf, sizeof(buf), n);
  assert(!strcmp(buf, "9999999,TTL,TONE_OFF,1\n"));

  n = fmtTTL(buf, sizeof(buf), 10000000UL, "TONE_OFF");   /* 2 h 46 min 40 s */
  assertFits(buf, sizeof(buf), n);
  assert(!strcmp(buf, "10000000,TTL,TONE_OFF,1\n"));

  /* The old 24-byte buffer: the 8-digit line no longer fits, and is now dropped
   * whole instead of being written without its '\n'. */
  char old[24];
  n = fmtTTL(old, sizeof(old), 10000000UL, "TONE_OFF");
  assert(lineBytesToWrite(n, sizeof(old)) == -1);
  printf("  TONE_OFF 7->8 digit boundary ok\n");
}

static void test_every_line_at_uint32_max() {
  char sl[SL_LINE_CAP];
  assertFits(sl, sizeof(sl), fmtSL(sl, sizeof(sl), MS_MAX, "S", 5, 1));
  assertFits(sl, sizeof(sl), fmtSL(sl, sizeof(sl), MS_MAX, "L", 2, 0));

  const char* ttlNames[] = {"TONE_ON", "TONE_OFF", "CHOICE", "RETURN"};
  for (unsigned i = 0; i < sizeof(ttlNames) / sizeof(ttlNames[0]); i++) {
    char ttl[TTL_LINE_CAP];
    assertFits(ttl, sizeof(ttl), fmtTTL(ttl, sizeof(ttl), MS_MAX, ttlNames[i]));
  }

  char off[CUE_OFF_LINE_CAP];
  assertFits(off, sizeof(off), fmtCueOff(off, sizeof(off), MS_MAX));

  char sol[SOL_LINE_CAP];
  assertFits(sol, sizeof(sol), fmtSol(sol, sizeof(sol), MS_MAX, 2, 4, MS_MAX));
  assertFits(sol, sizeof(sol), fmtRewardManual(sol, sizeof(sol), MS_MAX, 2, MS_MAX));

  char drop[TXDROP_LINE_CAP];
  assertFits(drop, sizeof(drop), fmtTxDrop(drop, sizeof(drop), MS_MAX, MS_MAX));

  char ver[VERSION_LINE_CAP];
  const char* fullSha = "0123456789abcdef0123456789abcdef01234567";   /* 40 chars */
  assertFits(ver, sizeof(ver),
             fmtVersion(ver, sizeof(ver), MS_MAX, 99, fullSha, "Dec 31 2026 23:59:59"));
  assertFits(ver, sizeof(ver),
             fmtVersion(ver, sizeof(ver), MS_MAX, 11, "bd2833b-dirty", "Dec  5 2026 10:15:00"));
  printf("  every builder fits at UINT32_MAX ok\n");
}

static void test_log_lines() {
  char buf[LOG_LINE_CAP];
  /* Every Log effect task_core emits, at UINT32_MAX with the widest numbers. */
  const Effect effects[] = {
    logN3("SESSION_SUMMARY", I32_WIDEST, I32_WIDEST, I32_WIDEST, ""),   /* worst case: 63 */
    logN2("STATUS", I32_WIDEST, I32_WIDEST, "1"),
    logN1("TRIAL", I32_WIDEST, "RIGHT"),
    logEvDur("REWARD", "CENTER", I32_WIDEST),
    logEv("OUTCOME", "INCORRECT"),
    logEv("CHOICE", "RIGHT"),
    logEv("RETURN_ARM", "ENTRY"),
    logEv("SESSION_COMPLETE", ""),
    logEv("PONG", ""),
    logEv("FX_OVERFLOW", ""),
  };
  for (unsigned i = 0; i < sizeof(effects) / sizeof(effects[0]); i++) {
    assertFits(buf, sizeof(buf), fmtLog(buf, sizeof(buf), MS_MAX, effects[i]));
  }
  assert(fmtLog(buf, sizeof(buf), MS_MAX, effects[0]) == 63);

  assertFits(buf, sizeof(buf), fmtLog(buf, sizeof(buf), 123, logEvDur("REWARD", "CENTER", 300)));
  assert(!strcmp(buf, "123,REWARD,CENTER,300\n"));
  assertFits(buf, sizeof(buf), fmtLog(buf, sizeof(buf), 7, logN2("STATUS", 3, 2, "1")));
  assert(!strcmp(buf, "7,STATUS,3,2,1\n"));

  /* Too long for the buffer: reported as not fitting, so it is dropped. */
  Effect tooLong = logEv("X", "0123456789012345678901234567890123456789012345678901234567890123");
  int n = fmtLog(buf, sizeof(buf), MS_MAX, tooLong);
  assert(lineBytesToWrite(n, sizeof(buf)) == -1);
  printf("  core Log lines ok\n");
}

static void test_exact_text() {
  char buf[SOL_LINE_CAP];
  fmtSol(buf, sizeof(buf), 42, 2, 4, 150);
  assert(!strcmp(buf, "42,SOL,2,4,150\n"));
  fmtRewardManual(buf, sizeof(buf), 42, 0, 70);
  assert(!strcmp(buf, "42,REWARD,0,MANUAL,70\n"));
  char sl[SL_LINE_CAP];
  fmtSL(sl, sizeof(sl), 5, "S", 3, 1);
  assert(!strcmp(sl, "5,S,3,1\n"));
  char drop[TXDROP_LINE_CAP];
  fmtTxDrop(drop, sizeof(drop), 9, 0);
  assert(!strcmp(drop, "9,TXDROP,0\n"));
  char ver[VERSION_LINE_CAP];
  fmtVersion(ver, sizeof(ver), 1, 11, "8e7651b", "Oct 20 2026 12:00:00");
  assert(!strcmp(ver, "1,VERSION,11,8e7651b,Oct 20 2026 12:00:00\n"));
  printf("  exact line text ok\n");
}

/* Feed a string; return how many complete lines it produced and copy the last. */
static int feed(CmdLine& c, const char* s, char* last) {
  int ready = 0;
  for (; *s; s++) {
    if (cmdLineFeed(c, *s)) {
      ready++;
      strcpy(last, c.buf);
    }
  }
  return ready;
}

static void test_cmd_line() {
  CmdLine c;
  cmdLineReset(c);
  char last[CMD_LINE_CAP] = {0};

  assert(feed(c, "PING\n", last) == 1 && !strcmp(last, "PING"));
  assert(feed(c, "STATUS\r\n", last) == 1 && !strcmp(last, "STATUS"));
  assert(feed(c, "\n\r\n", last) == 0);                                /* empty lines */

  /* The longest real commands fit. */
  assert(feed(c, "CUE_ON,RETURN,20000,100,AM\n", last) == 1);
  assert(!strcmp(last, "CUE_ON,RETURN,20000,100,AM"));
  assert(feed(c, "CUE_ON,RETURN,32.125,100,AM\n", last) == 1);

  /* 31 chars fit (one byte for NUL); 32 do not. */
  char s31[CMD_LINE_CAP + 1];
  memset(s31, 'A', 31); s31[31] = '\n'; s31[32] = '\0';
  assert(feed(c, s31, last) == 1 && strlen(last) == 31);
  char s32[CMD_LINE_CAP + 2];
  memset(s32, 'A', 32); s32[32] = '\n'; s32[33] = '\0';
  assert(feed(c, s32, last) == 0);

  /* An over-long line is discarded to its '\n': its tail ("MODE,FULL") is never
   * parsed as a command, and the next line still works. */
  char junk[64];
  memset(junk, 'X', 31); strcpy(junk + 31, "MODE,FULL\n");
  last[0] = '\0';
  assert(feed(c, junk, last) == 0);
  assert(feed(c, "PING\n", last) == 1 && !strcmp(last, "PING"));
  printf("  command accumulator ok\n");
}

int main() {
  printf("Running line_format tests...\n");
  test_lineBytesToWrite();
  test_tone_off_boundary();
  test_every_line_at_uint32_max();
  test_log_lines();
  test_exact_text();
  test_cmd_line();
  printf("ALL TESTS PASSED\n");
  return 0;
}
