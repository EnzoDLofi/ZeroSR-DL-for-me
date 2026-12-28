    // Included inside the ordinary host replay's main after device setup.
    NEED(!answers && !fstate && !passes && !loops && !drop && !slip && !lead && !stock && quiet);
    NEED(w == RZ_IN_W && h == RZ_IN_H && ow == RZ_W && oh == RZ_H && pattern == 1 && ms == 17);
    NEED(g_jsr_cfg.grid_mode == JSR_GRID_ANY && g_jsr_cfg.temporal && g_jsr_cfg.verify);
    NEED(!!g_jsr_cfg.post_motion == rz_requested);
    const size_t in = (size_t)w * h * 4;
    VkBuffer ub;
    VkDeviceMemory um;
    uint8_t *up = host_buffer(in, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, &ub, &um);
    struct jsr_img scenes[RZ_N];
    memset(scenes, 0, sizeof scenes);
    struct { int phase, dx, dy; } offsets[RZ_N];
    const VkImageUsageFlags flags = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT |
                                    VK_IMAGE_USAGE_SAMPLED_BIT;
    for (unsigned f = 0; f < RZ_N; ++f) {
        unsigned index;
        int phase;
        float jx, jy;
        NEED(fscanf(fl, "%u %d %f %f", &index, &phase, &jx, &jy) == 4 && index == f && phase == (int)(f % 4));
        offsets[f].phase = phase;
        offsets[f].dx = (int)lroundf(jx * 16);
        offsets[f].dy = (int)lroundf(jy * 16);
        NEED(fread(up, 1, in, fi) == in);
        NEED(jsr_img_create(&scenes[f], w, h, FX_FORMAT, flags) == 0);
        rz_record();
        barrier(cmdb, scenes[f].img, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, 0, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
        VkBufferImageCopy a = {.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
                               .imageExtent = {(uint32_t)w, (uint32_t)h, 1}};
        vkCmdCopyBufferToImage(cmdb, ub, scenes[f].img, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &a);
        rz_submit();
        rz_retire();
    }
    char tail;
    NEED(getc(fi) == EOF && !ferror(fi) && fscanf(fl, " %c", &tail) == EOF && !ferror(fl));
    NEED(!fclose(fi) && !fclose(fl));
    release_mapped_buffer(ub, um);
    struct rz_control { int verdict, locks, voted, rotation, enhanced; } original[RZ_N];
    for (unsigned pass = 0; pass < rz.warm + rz.cycles + 2; ++pass) {
        rz_phase(pass);
        // A clip always starts empty. Keep images, descriptors and pipelines.
        memset(&rz_ledger, 0, sizeof rz_ledger);
        memset(&g_jsr_history, 0, sizeof g_jsr_history);
        memset(&g_acc.c, 0, sizeof g_acc.c);
        memset(g_acc_label, 0, sizeof g_acc_label);
        memset(g_jsr_jx, 0, sizeof g_jsr_jx);
        memset(g_jsr_jy, 0, sizeof g_jsr_jy);
        g_jsr_reset_pending = 1;
        g_jsr_head = g_probe_wr = g_probe_after_resize = 0;
        g_jsr_last_scene = VK_NULL_HANDLE;
        g_probe_armed[0] = g_probe_armed[1] = 0;
        g_jsr_frames_locked = g_jsr_frames_run = g_jsr_frames_grid = g_jsr_post_sources = 0;
        jsr_verify_reset(&g_verify);
        rz_seen = 0;
        for (unsigned f = 0; f < RZ_N; ++f) {
            sim_ns += (uint64_t)ms * 1000000;
            struct jitter_shm_state *s = &rz_ledger;
            s->magic = JITTER_SHM_MAGIC;
            s->version = JITTER_SHM_VERSION;
            s->mode = 2;
            s->pattern = pattern;
            s->game_pid = 4242;
            s->target_w = w;
            s->target_h = h;
            s->flags = JITTER_SHM_FLAG_ACTIVE;
            s->head_frame_idx = 1000 + f;
            s->seq_begin += 2;
            s->seq_end = s->seq_begin;
            s->slots[(1000 + f) % JITTER_SHM_RING] = (struct jitter_shm_slot){
                1000 + f, sim_ns, offsets[f].phase, 4, offsets[f].dx, offsets[f].dy, 1, 204};
            rz_record();
            vkp_effects_input_begin(cmdb, 0);
            rz_start(f);
            int rw = 0, rh = 0;
            VkImage res = vkp_effects_run(cmdb, scenes[f].img, w, h, ow, oh, &rw, &rh);
            NEED(res && res != scenes[f].img && rw == ow && rh == oh);
            rz_end();
            if (rz.snapshot) rz_copy(res);
            // The ordinary chain consumes a transfer-destination image and
            // leaves its source in TRANSFER_SRC. Restore it for the next pass.
            barrier(cmdb, scenes[f].img, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                    VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_PIPELINE_STAGE_TRANSFER_BIT,
                    VK_ACCESS_TRANSFER_READ_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
            rz_submit();
            vkp_effects_input_submitted(cmdb);
            rz_retire();
            vkp_effects_input_complete(cmdb);
            int voted = g_acc.state > 0 && g_acc.c.voted;
            struct rz_control current = {g_verify.verdict, (int)g_jsr_frames_locked, voted,
                                         voted ? g_acc_label[g_acc.c.head].rotation : -1, (int)g_jsr_post_sources};
            if (!pass) original[f] = current;
            else NEED(!memcmp(&original[f], &current, sizeof current));
        }
        NEED(g_jsr_frames_run == RZ_N && g_jsr_frames_grid == RZ_N);
        if (!pass) rz_mask = rz_seen;
        else NEED(rz_mask == rz_seen);
    }
    rz_finish(fo);
    NEED(!fclose(fo));
    printf("RZ_PROBE %u %u\n", rz_requested, rz_mask);
    for (int f = 0; f < RZ_N; ++f) {
        struct rz_control r = original[f];
        printf("RZ_Z %d %d %d %d %d %d\n", f, r.verdict, r.locks, r.voted, r.rotation, r.enhanced);
        jsr_img_destroy(&scenes[f]);
    }
