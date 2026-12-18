// Inside a dashboard frame, an observer with no root measures against the outer window, so
// Starlight's "On this page" band sits off by the outer header. The frame's own document is the right root.
(() => {
  const Native = window.IntersectionObserver;
  if (window.parent === window || !Native) return;
  window.IntersectionObserver = class extends Native {
    constructor(callback, options = {}) {
      super(callback, {...options, root: options.root ?? document});
    }
  };
})();
