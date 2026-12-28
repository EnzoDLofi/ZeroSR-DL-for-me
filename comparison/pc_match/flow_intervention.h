/* Host-only intervention, included in a temporary copy of chain_replay.c.
 * Replace a complete R16G16_SFLOAT plane after Half. The render-pass writes
 * and both fragment and compute reads must be ordered around the transfer. */
static struct {
    FILE *stream;
    VkBuffer buffer;
    VkDeviceMemory memory;
    uint8_t *mapped;
    size_t bytes;
    unsigned draws;
} observation;

static void open_observation(unsigned width, unsigned height) {
    const char *path = getenv("ZERO_DIAGNOSTIC_FLOW");
    if (!path) return;
    observation.stream = fopen(path, "rb");
    NEED(observation.stream);
    observation.bytes = 4u * ((width + 1) / 2) * ((height + 1) / 2);
    observation.mapped = host_buffer(observation.bytes, VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
                                     &observation.buffer, &observation.memory);
    NEED(observation.mapped);
}

static void read_observation(void) {
    if (observation.stream)
        NEED(fread(observation.mapped, 1, observation.bytes, observation.stream) == observation.bytes);
}

static void substitute_flow(VkCommandBuffer cmd, VkImage image, unsigned width, unsigned height) {
    if (!observation.stream) return;
    NEED(4u * width * height == observation.bytes);
    barrier(cmd, image, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
            VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT,
            VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
    const VkBufferImageCopy region = {
        .imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, .imageExtent = {width, height, 1}};
    vkCmdCopyBufferToImage(cmd, observation.buffer, image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &region);
    barrier(cmd, image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
            VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT,
            VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_ACCESS_MEMORY_READ_BIT);
    ++observation.draws;
}

static void close_observation(void) {
    if (!observation.stream) return;
    NEED(getc(observation.stream) == EOF && feof(observation.stream) && !ferror(observation.stream));
    NEED(fclose(observation.stream) == 0);
    release_mapped_buffer(observation.buffer, observation.memory);
    fprintf(stderr, "diagnostic_flow %u\n", observation.draws);
}
