// Included only by the private replay copy of jitter_sr_hook.h.
static struct jitter_shm_state rz_ledger;
static int rz_shm(struct jitter_shm_state *out) {
    RZ_CHECK(rz_ledger.magic == JITTER_SHM_MAGIC && rz_ledger.version == JITTER_SHM_VERSION &&
             rz_ledger.seq_begin && !(rz_ledger.seq_begin & 1) && rz_ledger.seq_begin == rz_ledger.seq_end);
    *out = rz_ledger;
    return 1;
}

// The production detector normally reads the previous crop on CPU. The
// optional shadow diagnostic feeds precisely the previous GPU crop from
// calibration, with a second independent capture after the busy window.
enum { RZ_CROP = JSR_PROBE_W * JSR_PROBE_H * 4 };
static uint8_t rz_crops[RZ_N][RZ_CROP];
static uint32_t rz_seen, rz_mask;
static int rz_shadow_probe(void) {
    return rz.shadow && rz.cycle && rz.cycle <= rz.warm + rz.cycles;
}
static uint8_t *rz_probe(uint8_t *actual, uint64_t fidx) {
    RZ_CHECK(fidx >= 1000 && fidx < 1000 + RZ_N);
    unsigned index = (unsigned)fidx - 1000;
    uint32_t bit = 1u << index;
    RZ_CHECK(!(rz_seen & bit));
    rz_seen |= bit;
    if (!rz.cycle) memcpy(rz_crops[index], actual, RZ_CROP);
    else {
        RZ_CHECK(rz_mask & bit);
        if (rz_shadow_probe()) return rz_crops[index];
        if (rz.cycle == rz.warm + rz.cycles + 1) RZ_CHECK(!memcmp(actual, rz_crops[index], RZ_CROP));
    }
    return actual;
}
