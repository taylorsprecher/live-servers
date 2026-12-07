/*
 * usb_bridge.c — USB-SOVEREIGN serial bridge core, C99 port.
 *
 * A from-scratch C port of the deterministic core of Taylor's
 * USB-SOVEREIGN UnifiedSerialController (the Python original:
 * services/usb-sovereign/backend/controller.py in the live-servers
 * repo, adapted from the 'Cport to Coort' specification). Directed
 * 2026-11-19: "Do the same for USB AND HDMI" — the C-Port treatment
 * applied to USB-SOVEREIGN, including the HDMI bridge pair
 * COM_HDMI1 <-> COM_HDMI2 (115200 baud) from the 'Cport to Coort'
 * spec update (2026-11-10), built into the Python controller in the
 * same change. The HDMI pair is the Apple TV link (Taylor,
 * 2026-11-19): the device on COM_HDMI1 <-> COM_HDMI2 is the
 * Apple TV ('Cave'). One portable C99 file, standard library only; builds
 * and runs in a phone shell (iSH / a-Shell) or any desktop.
 *
 * Build:  cc -O2 -std=c99 -Wall -Wextra -o usb_bridge usb_bridge.c -lm
 *
 * What is ported (behavior-identical to the Python original):
 *   - The port plant: paired ports COM1<->COM2 (9600), Sport<->Coort
 *     (115200), COM_HDMI1<->COM_HDMI2 (115200); ingest sources LH,
 *     FSH (9600), BT, WIFI, LAN (115200); uplink CELL / ZILTB
 *     (115200); bio-telemetry mirror targets COM3 / COM4 (9600).
 *   - Paired forwarding with byte purity (spec R1: forwarded bytes
 *     are never mutated), on the controller's 10 ms yield cycle.
 *   - Telemetry fan-out per ingested frame (the Python publishes an
 *     MQTT envelope, appends to the local store, buffers an S3 batch
 *     entry and a DynamoDB record per frame; here those sinks are
 *     counters with the same cardinalities).
 *   - The failover gate: cellular silence > 5.0 s binds ZILTB until
 *     cellular returns; engagements counted. Cellular availability
 *     follows the plant's pattern: 14 s up / 12 s down.
 *   - Bio-telemetry mirroring: an LH frame headed 0x41A0 is mirrored
 *     byte-for-byte to COM3, an FSH frame headed 0x41B0 to COM4.
 *   - Simulated device traffic with the plant's frame headers
 *     (including 'AD1'/'AD2' for the HDMI pair) and shapes; LH/FSH
 *     emit their surge/pulse event header every 5th frame.
 *
 * What is deliberately NOT ported (host concerns, not bridge logic):
 *   the asyncio runtime, the dashboard HTTP/WebSocket server, the
 *   socat PTY hardware plane, and the AWS sink activation gates —
 *   the Python runs those around this same core.
 *
 * Modes:
 *   ./usb_bridge --selftest
 *       Scripted checks of the behaviors the Python stage-1 suite
 *       asserts: pair forwarding byte purity (incl. the HDMI pair),
 *       mirror routing and non-mirroring, the 5 s failover gate and
 *       stand-down, ingest-only sources. PASS/FAIL per check.
 *   ./usb_bridge --simulate [--seconds N] [--seed S]
 *       Runs the full simulated plant (default 60 s of bridge time,
 *       10 ms steps), then prints per-source counters and an exact
 *       reconciliation: every fed byte is ingested exactly once,
 *       pair byte counts cross-match (A in == B transmitted), and
 *       published envelopes == ingested frames.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <math.h>

/* ------------------------------------------------------------------ */
/* Byte buffer                                                         */
/* ------------------------------------------------------------------ */
typedef struct {
    uint8_t *data;
    size_t   len;
    size_t   cap;
} Buf;

static void die_oom(void)
{
    fprintf(stderr, "ERROR: out of memory\n");
    exit(1);
}

static void buf_put(Buf *b, const uint8_t *src, size_t n)
{
    if (b->len + n > b->cap) {
        size_t need = b->len + n;
        b->cap = b->cap ? b->cap : 1024;
        while (b->cap < need) b->cap *= 2;
        b->data = realloc(b->data, b->cap);
        if (!b->data) die_oom();
    }
    memcpy(b->data + b->len, src, n);
    b->len += n;
}

/* ------------------------------------------------------------------ */
/* Ports (SimulatedSerialPort equivalent)                              */
/* ------------------------------------------------------------------ */
typedef struct {
    const char *name;
    int         baudrate;
    Buf         rx;               /* bytes fed by the device side */
    Buf         tx;               /* bytes the controller wrote out */
    uint64_t    bytes_received;   /* device-side feed counter */
    uint64_t    bytes_transmitted;
    bool        open;
} Port;

enum {
    P_COM1, P_COM2, P_SPORT, P_COORT, P_HDMI1, P_HDMI2,
    P_CELL, P_ZILTB, P_LH, P_FSH, P_BT, P_WIFI, P_LAN,
    P_COM3, P_COM4, P_COUNT
};

static Port ports[P_COUNT];

static void port_init(void)
{
    static const struct { const char *name; int baud; } defs[P_COUNT] = {
        {"COM1", 9600}, {"COM2", 9600},
        {"Sport", 115200}, {"Coort", 115200},
        {"COM_HDMI1", 115200}, {"COM_HDMI2", 115200},
        {"CELL", 115200}, {"ZILTB", 115200},
        {"LH", 9600}, {"FSH", 9600},
        {"BT", 115200}, {"WIFI", 115200}, {"LAN", 115200},
        {"COM3", 9600}, {"COM4", 9600},
    };
    for (int i = 0; i < P_COUNT; i++) {
        ports[i].name = defs[i].name;
        ports[i].baudrate = defs[i].baud;
        ports[i].open = true;
    }
}

static void port_feed(Port *p, const uint8_t *data, size_t n)
{
    if (!p->open) return;
    buf_put(&p->rx, data, n);
    p->bytes_received += n;
}

static size_t port_read_all(Port *p, Buf *out)
{
    size_t n = p->rx.len;
    if (n) {
        buf_put(out, p->rx.data, n);
        p->rx.len = 0;
    }
    return n;
}

static void port_write(Port *p, const uint8_t *data, size_t n)
{
    if (!p->open) return;
    buf_put(&p->tx, data, n);
    p->bytes_transmitted += n;
}

/* ------------------------------------------------------------------ */
/* Controller (UnifiedSerialController equivalent)                     */
/* ------------------------------------------------------------------ */
#define FAILOVER_THRESHOLD_S 5.0

typedef struct {
    uint64_t bytes;
    uint64_t frames;
} SourceStats;

static SourceStats stats[P_COUNT];       /* ingest-side, per source */
static uint64_t mirror_frames[2];        /* COM3, COM4 */
static uint64_t mirror_bytes[2];
static uint64_t published;               /* MQTT envelopes */
static uint64_t s3_buffered;             /* S3 batch entries */
static uint64_t dynamodb_records;
static double   last_cell_activity;
static bool     ziltb_active;
static unsigned long failover_engagements;
static double   sim_now;

static const int PAIR_IDX[3][2] = {
    {P_COM1, P_COM2}, {P_SPORT, P_COORT}, {P_HDMI1, P_HDMI2},
};
static const int INGEST_IDX[] = {P_LH, P_FSH, P_BT, P_WIFI, P_LAN};

static void ingest(int src, size_t n)
{
    published++;
    s3_buffered++;
    dynamodb_records++;
    stats[src].bytes += n;
    stats[src].frames += 1;
}

static void maybe_mirror(int src, const uint8_t *data, size_t n)
{
    int target = -1, slot = -1;
    if (src == P_LH && n >= 2 && data[0] == 0x41 && data[1] == 0xA0) {
        target = P_COM3; slot = 0;
    } else if (src == P_FSH && n >= 2 && data[0] == 0x41 && data[1] == 0xB0) {
        target = P_COM4; slot = 1;
    }
    if (target < 0) return;
    port_write(&ports[target], data, n);   /* byte-identical (R1) */
    mirror_frames[slot]++;
    mirror_bytes[slot] += n;
}

static void controller_process(void)
{
    Buf tmp = {0};

    /* 1. Paired forwarding loops (R1/R2) */
    for (int i = 0; i < 3; i++) {
        int a = PAIR_IDX[i][0], b = PAIR_IDX[i][1];
        if (ports[a].rx.len) {
            tmp.len = 0;
            size_t n = port_read_all(&ports[a], &tmp);
            port_write(&ports[b], tmp.data, n);
            ingest(a, n);
        }
        if (ports[b].rx.len) {
            tmp.len = 0;
            size_t n = port_read_all(&ports[b], &tmp);
            port_write(&ports[a], tmp.data, n);
            ingest(b, n);
        }
    }

    /* 2. Cellular ingestion + ZilTB failover gate */
    if (ports[P_CELL].rx.len) {
        tmp.len = 0;
        size_t n = port_read_all(&ports[P_CELL], &tmp);
        ingest(P_CELL, n);
        last_cell_activity = sim_now;
        if (ziltb_active) {
            printf("[CELL] Cellular connection restored. "
                   "Standing down ZilTB.\n");
            ziltb_active = false;
        }
    }
    if ((sim_now - last_cell_activity > FAILOVER_THRESHOLD_S)
            && !ziltb_active) {
        printf("[FAILOVER] Out of Cell Tower range. Automatically "
               "binding connection to ZilTB...\n");
        ziltb_active = true;
        failover_engagements++;
    }
    if (ziltb_active && ports[P_ZILTB].rx.len) {
        tmp.len = 0;
        size_t n = port_read_all(&ports[P_ZILTB], &tmp);
        ingest(P_ZILTB, n);
    }

    /* 3. Ingest streams + bio-telemetry mirroring */
    for (size_t i = 0; i < sizeof(INGEST_IDX) / sizeof(INGEST_IDX[0]); i++) {
        int s = INGEST_IDX[i];
        if (ports[s].rx.len) {
            tmp.len = 0;
            size_t n = port_read_all(&ports[s], &tmp);
            ingest(s, n);
            maybe_mirror(s, tmp.data, n);
        }
    }
    free(tmp.data);
}

static void controller_reset(void)
{
    for (int i = 0; i < P_COUNT; i++) {
        free(ports[i].rx.data);
        free(ports[i].tx.data);
    }
    memset(ports, 0, sizeof(ports));
    memset(stats, 0, sizeof(stats));
    memset(mirror_frames, 0, sizeof(mirror_frames));
    memset(mirror_bytes, 0, sizeof(mirror_bytes));
    published = s3_buffered = dynamodb_records = 0;
    last_cell_activity = 0.0;
    ziltb_active = false;
    failover_engagements = 0;
    sim_now = 0.0;
    port_init();
}

/* ------------------------------------------------------------------ */
/* Deterministic PRNG (xorshift64*) — the Python plant's Mersenne     */
/* sequence is not reproduced; traffic shapes and ranges are.         */
/* ------------------------------------------------------------------ */
static uint64_t rng_state = 0x9E3779B97F4A7C15ull;

static uint64_t rng_next(void)
{
    uint64_t x = rng_state;
    x ^= x >> 12; x ^= x << 25; x ^= x >> 27;
    rng_state = x;
    return x * 0x2545F4914F6CDD1Dull;
}

static double rng_uniform(double lo, double hi)
{
    double u = (double)(rng_next() >> 11) / (double)(1ull << 53);
    return lo + u * (hi - lo);
}

static long rng_int(long lo, long hi)   /* inclusive */
{
    return lo + (long)(rng_next() % (uint64_t)(hi - lo + 1));
}

/* Frame headers from the Python plant (simulated_ports.FRAME_HEADERS),
 * plus the bio event headers. */
static const uint8_t *header_for(int src, size_t *len)
{
    static const uint8_t h_com1[]  = {0x41, 0x4C, 0x30};
    static const uint8_t h_com2[]  = {0x41, 0x4C, 0x31};
    static const uint8_t h_sport[] = {0x41, 0x53, 0x30};
    static const uint8_t h_coort[] = {0x41, 0x43, 0x31};
    static const uint8_t h_hdmi1[] = {0x41, 0x44, 0x31};   /* 'AD1' */
    static const uint8_t h_hdmi2[] = {0x41, 0x44, 0x32};   /* 'AD2' */
    static const uint8_t h_lh[]    = {0x41, 0x48, 0x30};
    static const uint8_t h_fsh[]   = {0x41, 0x46, 0x30};
    static const uint8_t h_bt[]    = {0x41, 0x42, 0x30};
    static const uint8_t h_wifi[]  = {0x41, 0x57, 0x30};
    static const uint8_t h_lan[]   = {0x41, 0x4C, 0x30};
    static const uint8_t h_cell[]  = {0x41, 0x54, 0x30};
    static const uint8_t h_ziltb[] = {0x41, 0x5A, 0x30};
    *len = 3;
    switch (src) {
        case P_COM1:  return h_com1;
        case P_COM2:  return h_com2;
        case P_SPORT: return h_sport;
        case P_COORT: return h_coort;
        case P_HDMI1: return h_hdmi1;
        case P_HDMI2: return h_hdmi2;
        case P_LH:    return h_lh;
        case P_FSH:   return h_fsh;
        case P_BT:    return h_bt;
        case P_WIFI:  return h_wifi;
        case P_LAN:   return h_lan;
        case P_CELL:  return h_cell;
        case P_ZILTB: return h_ziltb;
        default:      return h_com1;
    }
}

static void feed_frame(int src, const uint8_t *header, size_t hlen,
                       long payload_len)
{
    uint8_t frame[3 + 64];
    memcpy(frame, header, hlen);
    for (long i = 0; i < payload_len; i++)
        frame[hlen + i] = (uint8_t)(rng_next() & 0xFF);
    port_feed(&ports[src], frame, hlen + (size_t)payload_len);
}

/* ------------------------------------------------------------------ */
/* Self-test — scripted, exact                                         */
/* ------------------------------------------------------------------ */
static int check(const char *name, bool ok)
{
    printf("%s %s\n", ok ? "PASS" : "FAIL", name);
    return ok ? 0 : 1;
}

static int selftest(void)
{
    int failures = 0;
    controller_reset();

    /* HDMI pair forwarding, byte purity both directions. */
    const uint8_t msg1[] = {0x41, 0x44, 0x31, 9, 8, 7, 6, 5, 4, 3, 2, 1};
    port_feed(&ports[P_HDMI1], msg1, sizeof(msg1));
    controller_process();
    failures += check("HDMI1 -> HDMI2 forwarded byte-identical",
                      ports[P_HDMI2].tx.len == sizeof(msg1)
                      && memcmp(ports[P_HDMI2].tx.data, msg1,
                                sizeof(msg1)) == 0);
    failures += check("HDMI1 ingest counted (frames=1, published=1)",
                      stats[P_HDMI1].frames == 1 && published == 1);
    const uint8_t msg2[] = {0x41, 0x44, 0x32, 1, 1, 2, 3, 5, 8};
    port_feed(&ports[P_HDMI2], msg2, sizeof(msg2));
    controller_process();
    failures += check("HDMI2 -> HDMI1 forwarded byte-identical",
                      ports[P_HDMI1].tx.len == sizeof(msg2)
                      && memcmp(ports[P_HDMI1].tx.data, msg2,
                                sizeof(msg2)) == 0);

    /* The other two pairs, one direction each. */
    const uint8_t msg3[] = {0x41, 0x4C, 0x30, 42, 42, 42};
    port_feed(&ports[P_COM1], msg3, sizeof(msg3));
    controller_process();
    failures += check("COM1 -> COM2 forwarded byte-identical",
                      ports[P_COM2].tx.len == sizeof(msg3)
                      && memcmp(ports[P_COM2].tx.data, msg3,
                                sizeof(msg3)) == 0);
    const uint8_t msg4[] = {0x41, 0x53, 0x30, 7, 7};
    port_feed(&ports[P_SPORT], msg4, sizeof(msg4));
    controller_process();
    failures += check("Sport -> Coort forwarded byte-identical",
                      ports[P_COORT].tx.len == sizeof(msg4)
                      && memcmp(ports[P_COORT].tx.data, msg4,
                                sizeof(msg4)) == 0);

    /* Mirrors: surge frame mirrors, ordinary frame does not. */
    const uint8_t surge[] = {0x41, 0xA0, 0x30, 11, 22, 33};
    port_feed(&ports[P_LH], surge, sizeof(surge));
    controller_process();
    failures += check("LH 0x41A0 frame mirrored to COM3 byte-identical",
                      ports[P_COM3].tx.len == sizeof(surge)
                      && memcmp(ports[P_COM3].tx.data, surge,
                                sizeof(surge)) == 0
                      && mirror_frames[0] == 1);
    const uint8_t plain[] = {0x41, 0x48, 0x30, 1, 2};
    port_feed(&ports[P_LH], plain, sizeof(plain));
    controller_process();
    failures += check("ordinary LH frame NOT mirrored",
                      ports[P_COM3].tx.len == sizeof(surge)
                      && mirror_frames[0] == 1);
    const uint8_t pulse[] = {0x41, 0xB0, 0x30, 44, 55};
    port_feed(&ports[P_FSH], pulse, sizeof(pulse));
    controller_process();
    failures += check("FSH 0x41B0 frame mirrored to COM4 byte-identical",
                      ports[P_COM4].tx.len == sizeof(pulse)
                      && memcmp(ports[P_COM4].tx.data, pulse,
                                sizeof(pulse)) == 0
                      && mirror_frames[1] == 1);

    /* Failover gate: >5 s of cellular silence binds ZILTB. */
    controller_reset();
    sim_now = 6.0;   /* last_cell_activity = 0 -> 6 s of silence */
    controller_process();
    failures += check("failover binds ZILTB after >5 s silence",
                      ziltb_active && failover_engagements == 1);
    const uint8_t zframe[] = {0x41, 0x5A, 0x30, 3, 1, 4};
    port_feed(&ports[P_ZILTB], zframe, sizeof(zframe));
    controller_process();
    failures += check("ZILTB traffic ingested while failover active",
                      stats[P_ZILTB].frames == 1);
    const uint8_t cframe[] = {0x41, 0x54, 0x30, 2, 7};
    port_feed(&ports[P_CELL], cframe, sizeof(cframe));
    controller_process();
    failures += check("cellular return stands ZILTB down",
                      !ziltb_active && stats[P_CELL].frames == 1);

    /* Ingest-only sources never forward. */
    controller_reset();
    const uint8_t bframe[] = {0x41, 0x42, 0x30, 8, 8, 8};
    port_feed(&ports[P_BT], bframe, sizeof(bframe));
    controller_process();
    failures += check("BT ingested, nothing forwarded",
                      stats[P_BT].frames == 1
                      && ports[P_BT].tx.len == 0 && published == 1);

    printf("selftest: %s\n",
           failures == 0 ? "all checks passed" : "FAILURES present");
    return failures ? 1 : 0;
}

/* ------------------------------------------------------------------ */
/* Simulate — full plant, bridge-time steps of 10 ms                   */
/* ------------------------------------------------------------------ */
typedef struct {
    int    src;
    double next_feed;
    double lo, hi;         /* feed interval range, seconds */
    long   payload_lo, payload_hi;
    unsigned long count;   /* bio event cadence */
    bool   bio;
} Talker;

static bool cell_is_up(double t)
{
    double phase = fmod(t, 14.0 + 12.0);
    return phase < 14.0;
}

static int simulate(double seconds, uint64_t seed)
{
    controller_reset();
    rng_state = seed ? seed : 0x9E3779B97F4A7C15ull;

    Talker talkers[] = {
        {P_COM1, 0, 0.3, 1.4, 8, 48, 0, false},
        {P_COM2, 0, 0.3, 1.4, 8, 48, 0, false},
        {P_SPORT, 0, 0.3, 1.4, 8, 48, 0, false},
        {P_COORT, 0, 0.3, 1.4, 8, 48, 0, false},
        {P_HDMI1, 0, 0.3, 1.4, 8, 48, 0, false},
        {P_HDMI2, 0, 0.3, 1.4, 8, 48, 0, false},
        {P_LH, 0, 0.5, 1.6, 8, 48, 0, true},
        {P_FSH, 0, 0.5, 1.6, 8, 48, 0, true},
        {P_BT, 0, 0.3, 1.4, 8, 48, 0, false},
        {P_WIFI, 0, 0.3, 1.4, 8, 48, 0, false},
        {P_LAN, 0, 0.3, 1.4, 8, 48, 0, false},
        {P_CELL, 0, 0.4, 0.9, 16, 64, 0, false},
        {P_ZILTB, 0, 0.4, 0.9, 16, 64, 0, false},
    };
    const int n_talkers = (int)(sizeof(talkers) / sizeof(talkers[0]));
    for (int i = 0; i < n_talkers; i++)
        talkers[i].next_feed = rng_uniform(0.0, 0.5);

    for (sim_now = 0.0; sim_now < seconds; sim_now += 0.01) {
        for (int i = 0; i < n_talkers; i++) {
            Talker *t = &talkers[i];
            if (sim_now < t->next_feed) continue;
            bool gated = (t->src == P_CELL && !cell_is_up(sim_now))
                      || (t->src == P_ZILTB && cell_is_up(sim_now));
            if (!gated) {
                size_t hlen;
                const uint8_t *hdr = header_for(t->src, &hlen);
                static const uint8_t surge[] = {0x41, 0xA0, 0x30};
                static const uint8_t pulse[] = {0x41, 0xB0, 0x30};
                t->count++;
                if (t->bio && t->count % 5 == 0)
                    hdr = (t->src == P_LH) ? surge : pulse;
                feed_frame(t->src, hdr, hlen,
                           rng_int(t->payload_lo, t->payload_hi));
            }
            t->next_feed = sim_now + rng_uniform(t->lo, t->hi);
        }
        controller_process();
    }

    /* Report + exact reconciliation. */
    uint64_t fed_bytes = 0, ingested_bytes = 0, ingested_frames = 0;
    printf("--- per-source (ingested) ---\n");
    for (int i = 0; i < P_COUNT; i++) {
        fed_bytes += ports[i].bytes_received;
        if (i == P_COM3 || i == P_COM4) continue;
        ingested_bytes += stats[i].bytes;
        ingested_frames += stats[i].frames;
        printf("%-10s baud %-6d frames %-6llu bytes %llu\n",
               ports[i].name, ports[i].baudrate,
               (unsigned long long)stats[i].frames,
               (unsigned long long)stats[i].bytes);
    }
    printf("mirrors: COM3 %llu frames / %llu bytes, COM4 %llu / %llu\n",
           (unsigned long long)mirror_frames[0],
           (unsigned long long)mirror_bytes[0],
           (unsigned long long)mirror_frames[1],
           (unsigned long long)mirror_bytes[1]);
    printf("failover engagements: %lu\n", failover_engagements);
    printf("published envelopes: %llu\n", (unsigned long long)published);

    /* ZILTB bytes fed while the failover gate is still in its 5 s
     * silence delay (or after stand-down) sit in the port's receive
     * buffer, un-ingested — exactly as in the Python original, whose
     * controller only reads ZILTB while failover is bound. They are
     * accounted here as the buffered remainder. */
    uint64_t buffered = ports[P_ZILTB].rx.len;
    printf("ziltb buffered (fed, awaiting failover): %llu bytes\n",
           (unsigned long long)buffered);
    bool ok = true;
    ok = ok && fed_bytes == ingested_bytes + buffered;
    ok = ok && published == ingested_frames
            && s3_buffered == ingested_frames
            && dynamodb_records == ingested_frames;
    for (int i = 0; i < 3; i++) {
        int a = PAIR_IDX[i][0], b = PAIR_IDX[i][1];
        ok = ok && stats[a].bytes == ports[b].bytes_transmitted
                && stats[b].bytes == ports[a].bytes_transmitted;
    }
    printf("reconciliation: %s (fed == ingested + ziltb-buffered bytes; pair counts "
           "cross-match; published == frames == s3 == dynamodb)\n",
           ok ? "EXACT" : "MISMATCH");
    return ok ? 0 : 1;
}

int main(int argc, char **argv)
{
    double seconds = 60.0;
    uint64_t seed = 42;
    bool do_selftest = false, do_simulate = false;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--selftest") == 0) {
            do_selftest = true;
        } else if (strcmp(argv[i], "--simulate") == 0) {
            do_simulate = true;
        } else if (strcmp(argv[i], "--seconds") == 0 && i + 1 < argc) {
            seconds = atof(argv[++i]);
        } else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc) {
            seed = strtoull(argv[++i], NULL, 10);
        } else {
            fprintf(stderr, "ERROR: unknown or incomplete option %s\n",
                    argv[i]);
            return 1;
        }
    }

    if (do_selftest)
        return selftest();
    if (do_simulate)
        return simulate(seconds, seed);

    fprintf(stderr,
        "usage:\n"
        "  usb_bridge --selftest\n"
        "  usb_bridge --simulate [--seconds N] [--seed S]\n");
    return 1;
}
