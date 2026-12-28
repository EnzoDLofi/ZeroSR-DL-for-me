/* Isolated desktop replay only. Each fenced submission sees exactly two
 * completed motion/depth records. No access to instance IDs or RGB truth. */
#if defined(__ANDROID__) || defined(DD_ZERO_REPLAY) || defined(DD_ZERO_DRIVER)
#error Desktop diagnostic cannot be part of the Android or live worker
#endif
static VkDescriptorPool probe_pool;
static VkBuffer probe_buffer;
static VkDeviceMemory probe_memory;
static uint32_t *probe_words;
static size_t probe_in, probe_out, probe_stride;
static FILE *probe_fields[3];
static int probe_frames;

static void probe_open(int w, int h, int ow, int oh) {
    NEED(w > 0 && w <= 1920 && h > 0 && h <= 1080 && ow >= w && ow <= 1920 && oh >= h && oh <= 1080);
    const char *text = getenv("DIAGNOSTIC_SIGNALS");
    NEED(text && strlen(text) > 0 && strlen(text) <= 6 && strspn(text, "0123456789") == strlen(text));
    const unsigned mode = (unsigned)atoi(text);
    NEED(mode == 0 || mode == 64 || mode == 1 || mode == 2 || mode == 3 || mode == 5 || mode == 7 ||
         mode == 9 || mode == 17 || mode == 35 || mode == 65 || mode == 193 || mode == 257 ||
         mode == 321 || mode == 449 || mode == 513 || mode == 1025 || mode == 1537 ||
         mode == 2049 || mode == 4097 || mode == 6145 || mode == 2561 || mode == 4609 || mode == 6657 ||
         ((mode >> 13) >= 1 && (mode >> 13) <= 13 && (mode & 8191u) == 1u) ||
         ((mode >> 13) >= 14 && (mode >> 13) <= 18 && (mode & 8191u) == 0u));
    const char *paths[3] = {"/probe/flow.bin", "/probe/motion.rg16f", "/probe/depth.r32f"};
    const int need[3] = {(mode & 1) && !(mode & (4 | 16)), !!(mode & 4), (mode & 2) && !(mode & 32)};
    for (int k = 0; k < 3; k++) {
        probe_fields[k] = fopen(paths[k], "rb");
        NEED(!!probe_fields[k] == need[k]);
    }
    probe_in = (size_t)w * h;
    probe_out = (size_t)ow * oh;
    probe_stride = probe_out + 2 * probe_in;
    const size_t bytes = (1 + 2 * probe_stride) * sizeof(uint32_t);
    const VkDescriptorSetLayoutBinding b = {
        0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_FRAGMENT_BIT, NULL};
    const VkDescriptorSetLayoutCreateInfo ci = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, .bindingCount = 1, .pBindings = &b};
    OK(vkCreateDescriptorSetLayout(g_dev, &ci, NULL, &probe_dsl));
    probe_words = host_buffer(bytes, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, &probe_buffer, &probe_memory);
    NEED(probe_words);
    memset(probe_words, 0, bytes);
    /* Off selects the original shader. Dormant selects the modified
     * shader with every override disabled, to expose compiler drift. */
    probe_level = mode;
    probe_words[0] = mode == 64 ? 0 : mode;
    const VkDescriptorPoolSize size = {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1};
    const VkDescriptorPoolCreateInfo pool = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, .maxSets = 1,
        .poolSizeCount = 1, .pPoolSizes = &size};
    OK(vkCreateDescriptorPool(g_dev, &pool, NULL, &probe_pool));
    const VkDescriptorSetAllocateInfo alloc = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, .descriptorPool = probe_pool,
        .descriptorSetCount = 1, .pSetLayouts = &probe_dsl};
    OK(vkAllocateDescriptorSets(g_dev, &alloc, &probe_ds));
    const VkDescriptorBufferInfo info = {probe_buffer, 0, bytes};
    const VkWriteDescriptorSet update = {
        .sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, .dstSet = probe_ds,
        .descriptorCount = 1, .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .pBufferInfo = &info};
    vkUpdateDescriptorSets(g_dev, 1, &update, 0, NULL);
}

static void probe_next(int frame) {
    NEED(frame == probe_frames++);
    uint32_t *data = probe_words + 1;
    memcpy(data + probe_stride, data, probe_stride * sizeof(uint32_t));
    for (int k = 0; k < 3; k++) {
        const size_t n = k == 0 ? probe_out : probe_in;
        if (probe_fields[k]) NEED(fread(data, sizeof(uint32_t), n, probe_fields[k]) == n);
        data += n;
    }
}

static void probe_close(VkDevice dev) {
    fprintf(stderr, "diagnostic_signals=%u frames=%d\n", probe_level, probe_frames);
    for (int k = 0; k < 3; k++) {
        FILE *f = probe_fields[k];
        if (f) NEED(getc(f) == EOF && !ferror(f) && !fclose(f));
    }
    vkDestroyDescriptorPool(dev, probe_pool, NULL);
    vkDestroyDescriptorSetLayout(dev, probe_dsl, NULL);
    release_mapped_buffer(probe_buffer, probe_memory);
}
