import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { createRouter, createMemoryHistory, RouterView } from "vue-router";
import { createPinia, setActivePinia } from "pinia";
import FinishView from "./FinishView.vue";
import type { Session } from "@/types/lifting";

vi.mock("@/api/client", () => ({
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

import { api } from "@/api/client";

function session(done: boolean[]): Session {
  return {
    id: 1,
    title: "Upper A",
    date: "2026-01-23",
    comments: "",
    status: "active",
    started_at: "2026-01-23T07:31:00Z",
    finished_at: null,
    template_id: null,
    exercises: [
      {
        id: 10,
        title: "Bench",
        sets: done.map((d) => ({ weight: 100, reps: 5, done: d })),
        rest_seconds: 90,
        comments: "",
        position: 0,
        superset_group: null,
      },
    ],
  };
}

const placeholder = { template: "<div/>" };

async function mountFinish(done: boolean[]) {
  vi.mocked(api.get).mockResolvedValue({ data: session(done), error: null });
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/", name: "home", component: placeholder },
      { path: "/track/:id", name: "track", component: placeholder },
      { path: "/track/:id/finish", name: "track-finish", component: FinishView },
      { path: "/session/:id", name: "session-detail", component: placeholder },
    ],
  });
  await router.push("/track/1/finish");
  await router.isReady();
  const wrapper = mount(RouterView, { global: { plugins: [router] } });
  await flushPromises();
  return { wrapper, router };
}

describe("FinishView", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
    vi.mocked(api.delete).mockResolvedValue({ data: { message: "Session deleted" }, error: null });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("deletes a session with logged sets after confirming the count", async () => {
    const confirm = vi.fn(() => true);
    vi.stubGlobal("confirm", confirm);
    const { wrapper, router } = await mountFinish([true, true, false]);

    await wrapper.find("button.delete").trigger("click");
    await flushPromises();

    expect(confirm).toHaveBeenCalledWith("Delete this session and its 2 logged sets?");
    expect(api.delete).toHaveBeenCalledWith("/api/lifting/sessions/1/");
    expect(router.currentRoute.value.name).toBe("home");
  });

  it("keeps the session when the confirm is cancelled", async () => {
    vi.stubGlobal("confirm", vi.fn(() => false));
    const { wrapper, router } = await mountFinish([true]);

    await wrapper.find("button.delete").trigger("click");
    await flushPromises();

    expect(api.delete).not.toHaveBeenCalled();
    expect(router.currentRoute.value.name).toBe("track-finish");
  });

  it("offers Throw it away instead when nothing was logged", async () => {
    const { wrapper } = await mountFinish([false, false]);

    expect(wrapper.find("button.delete").exists()).toBe(false);
    expect(wrapper.text()).toContain("Throw it away");
  });
});
