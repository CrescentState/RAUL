// Validate the whole approved selection before closing any tab.
export async function execute(api, command, created) {
  if (command.action === "list") {
    const windows = await api.windows.getAll({populate: true, windowTypes: ["normal", "popup"]});
    return {windows: windows.filter(w => !w.incognito).map(w => ({
      id: w.id, focused: w.focused, createdAt: created[w.id] || 0,
      tabs: (w.tabs || []).map(t => ({id: t.id, windowId: t.windowId,
        title: t.title || "", url: t.url || "", active: t.active, pinned: t.pinned}))
    }))};
  }
  if (command.action !== "close" || !Array.isArray(command.tabs) || !command.tabs.length) {
    throw new Error("Invalid command");
  }
  for (const expected of command.tabs) {
    const actual = await api.tabs.get(expected.id);
    if (actual.windowId !== expected.windowId || (actual.url || "") !== expected.url ||
        (actual.title || "") !== expected.title || actual.pinned !== expected.pinned) {
      throw new Error("Selection changed since preview; nothing closed. Prepare a fresh preview.");
    }
  }
  const closed = [], failed = [];
  for (const expected of command.tabs) {
    try {
      // Recheck each tab immediately before removal as earlier closes can take time.
      const actual = await api.tabs.get(expected.id);
      if (actual.windowId !== expected.windowId || (actual.url || "") !== expected.url ||
          (actual.title || "") !== expected.title || actual.pinned !== expected.pinned) {
        throw new Error("Tab changed; not closed");
      }
      await api.tabs.remove(expected.id);
      closed.push(expected.id);
    } catch (error) {
      failed.push({id: expected.id, error: String(error.message || error)});
    }
  }
  return {closed, failed};
}
