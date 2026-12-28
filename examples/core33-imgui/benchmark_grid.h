// SPDX-License-Identifier: GPL-3.0-or-later
// Opt-in load for the unmodified Dear ImGui OpenGL backend. A clipped
// meter in each cell creates a real scissor change and a draw boundary.
namespace benchmark_grid {
constexpr int left = 120, top = 232, columns = 32;
constexpr int rows = PS5_IMGUI_BENCHMARK_GRID / columns;
// Keep the image area and original probes fixed when doubling the commands.
constexpr int height = 160, cell_w = 52, cell_h = height / rows, width = columns * cell_w;
static_assert(height % rows == 0 && cell_h > 4, "invalid meter height");
constexpr ImU32 divider = IM_COL32(29, 44, 71, 255);
constexpr ImU32 empty = IM_COL32(46, 68, 97, 255);

static void draw(ImDrawList* list, unsigned frame)
{
    list->AddRectFilled(ImVec2(left, top), ImVec2(left + width, top + height), divider);
    for (int i = 0; i < rows * columns; ++i) {
        int x = left + i % columns * cell_w, y = top + i / columns * cell_h;
        int extent = 8 + (frame + 19u * i) % 36;
        ImU32 lit = IM_COL32(40 + i % columns, 160 + i / columns, 220, 255);
        int inset = 2;
#ifdef PS5_IMGUI_HOST_REFERENCE
        if (i == PS5_IMGUI_BENCHMARK_GRID - 90 && getenv("PS5_TEST_IMGUI_BAD_CLIP")) --inset;
#endif
        list->PushClipRect(ImVec2(x + inset, y + 2), ImVec2(x + cell_w - 2, y + cell_h - 2), true);
        // Deliberately overdraw. A stale or missing clip will erase the dividers.
        list->AddRectFilled(ImVec2(x, y), ImVec2(x + cell_w, y + cell_h), empty);
        list->AddRectFilled(ImVec2(x, y), ImVec2(x + extent, y + cell_h), lit);
        list->PopClipRect();
    }
}

static bool verify(unsigned frame)
{
    // Read one region outside the measured loop. Validate every pixel,
    // including both sides of each moving boundary and all four margins.
    static unsigned char pixels[height][width][4];
    glReadPixels(left, 1080 - top - height, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    if (!check(glGetError() == GL_NO_ERROR, "grid readback")) return false;
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            int row = y / cell_h, col = x / cell_w;
            int dx = x % cell_w, dy = y % cell_h;
            bool gap = dx < 2 || dy < 2 || dx >= cell_w - 2 || dy >= cell_h - 2;
            int extent = 8 + (frame + 19u * (row * columns + col)) % 36;
            ImU32 color = gap ? divider : dx < extent ? IM_COL32(40 + col, 160 + row, 220, 255) : empty;
            const unsigned char* p = pixels[height - y - 1][x];
            if (p[0] != ((color >> IM_COL32_R_SHIFT) & 255) ||
                p[1] != ((color >> IM_COL32_G_SHIFT) & 255) ||
                p[2] != ((color >> IM_COL32_B_SHIFT) & 255) || p[3] != 255) {
                printf("[ps5-imgui] FAIL grid pixel %d,%d frame=%u got=%u,%u,%u,%u\n",
                       x, y, frame, p[0], p[1], p[2], p[3]);
                return false;
            }
        }
    }
    return true;
}
} // namespace benchmark_grid
