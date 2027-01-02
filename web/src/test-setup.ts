import { configure } from "@testing-library/react";

// Under a full parallel run, the default 1s wait for findBy* is too tight for
// the debounced refresh chains in App; keep assertions the same, widen the wait.
configure({ asyncUtilTimeout: 5000 });

// The editor of the message box measures its text, which jsdom does not lay out.
Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
Range.prototype.getBoundingClientRect = () => new DOMRect();
