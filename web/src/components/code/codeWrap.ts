import { createContext, useContext } from "react";

/** The "Wrap code lines" setting. Code views follow it unless a view's own switch says otherwise. */
export const CodeWrapContext = createContext(false);

export const useCodeWrap = () => useContext(CodeWrapContext);
