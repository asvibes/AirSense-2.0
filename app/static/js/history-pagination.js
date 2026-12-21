(() => {
  "use strict";

  function orderChronologically(entries) {
    return [...entries].sort((a, b) =>
      Date.parse(b.measured_at) - Date.parse(a.measured_at)
      || String(a.id).localeCompare(String(b.id))
    );
  }

  function paginate(entries, requestedPage, pageSize = 10) {
    const totalPages = Math.max(1, Math.ceil(entries.length / pageSize));
    const page = Math.min(Math.max(0, requestedPage), totalPages - 1);
    return {
      page,
      totalPages,
      entries: entries.slice(page * pageSize, (page + 1) * pageSize)
    };
  }

  const api = { orderChronologically, paginate };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (typeof window !== "undefined") window.HistoryPagination = api;
})();
