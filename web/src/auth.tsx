import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

import { readToken, writeToken } from "./api";

interface AdminState {
  token: string;
  signedIn: boolean;
  signIn: (token: string) => void;
  signOut: () => void;
}

const AdminContext = createContext<AdminState | null>(null);

export function AdminProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string>(() => readToken());
  const value = useMemo<AdminState>(
    () => ({
      token,
      signedIn: token.length > 0,
      signIn: (next: string) => {
        const trimmed = next.trim();
        writeToken(trimmed);
        setToken(trimmed);
      },
      signOut: () => {
        writeToken("");
        setToken("");
      },
    }),
    [token],
  );
  return <AdminContext.Provider value={value}>{children}</AdminContext.Provider>;
}

export function useAdmin(): AdminState {
  const value = useContext(AdminContext);
  if (!value) {
    throw new Error("useAdmin must be used inside AdminProvider");
  }
  return value;
}
