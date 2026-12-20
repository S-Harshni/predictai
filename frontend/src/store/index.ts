import { configureStore, createSlice, type PayloadAction } from "@reduxjs/toolkit";
import { useDispatch, useSelector } from "react-redux";
import type { LiveEvent, Me } from "../api/types";

/** Redux holds only shared client state: who is signed in and the live connection. Server data lives in TanStack Query. */
type AuthStatus = "checking" | "signed_in" | "signed_out";
interface AuthState {
  status: AuthStatus;
  user: Me | null;
  expired: boolean;
}

const authSlice = createSlice({
  name: "auth",
  initialState: { status: "checking", user: null, expired: false } as AuthState,
  reducers: {
    signedIn(state, action: PayloadAction<Me>) {
      state.status = "signed_in";
      state.user = action.payload;
      state.expired = false;
    },
    signedOut(state, action: PayloadAction<{ expired?: boolean } | undefined>) {
      state.expired = Boolean(action.payload?.expired && state.status === "signed_in");
      state.status = "signed_out";
      state.user = null;
    },
  },
});

export type ConnectionState = "idle" | "connecting" | "open" | "reconnecting" | "offline";
interface LiveState {
  connection: ConnectionState;
  attempts: number;
  events: LiveEvent[];
  lastEventAt: string | null;
}

const liveSlice = createSlice({
  name: "live",
  initialState: { connection: "idle", attempts: 0, events: [], lastEventAt: null } as LiveState,
  reducers: {
    connection(state, action: PayloadAction<{ state: ConnectionState; attempts?: number }>) {
      state.connection = action.payload.state;
      if (action.payload.attempts !== undefined) state.attempts = action.payload.attempts;
    },
    received(state, action: PayloadAction<LiveEvent>) {
      if (state.events.some((e) => e.event_id === action.payload.event_id)) return; // duplicate delivery
      state.events = [action.payload, ...state.events].slice(0, 50);
      state.lastEventAt = action.payload.at;
    },
    reset() {
      return { connection: "idle" as ConnectionState, attempts: 0, events: [], lastEventAt: null };
    },
  },
});

export const { signedIn, signedOut } = authSlice.actions;
export const live = liveSlice.actions;

export const store = configureStore({ reducer: { auth: authSlice.reducer, live: liveSlice.reducer } });
export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;
export const useAppDispatch = useDispatch.withTypes<AppDispatch>();
export const useAppSelector = useSelector.withTypes<RootState>();
