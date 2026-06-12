import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import api from '../api';

const SessionContext = createContext(null);

export function SessionProvider({ children }) {
  const [sessions, setSessions] = useState([]);
  const [activeSession, setActiveSession] = useState(null);

  const loadSessions = useCallback(async () => {
    try {
      const res = await api.get('/agent/sessions');
      setSessions(res.data);
    } catch (e) {
      // not logged in
    }
  }, []);

  const loadSession = useCallback(async (id) => {
    try {
      const [sessionRes, msgRes] = await Promise.all([
        api.get(`/agent/sessions/${id}`),
        api.get(`/agent/sessions/${id}/messages`),
      ]);
      setActiveSession(sessionRes.data);
      return { session: sessionRes.data, messages: msgRes.data };
    } catch (e) {
      return null;
    }
  }, []);

  const handleNewSession = useCallback(() => {
    setActiveSession(null);
    loadSessions();
  }, [loadSessions]);

  const handleDeleteSession = useCallback(async (sid) => {
    try {
      await api.delete(`/agent/sessions/${sid}`);
      if (activeSession?.id === sid) handleNewSession();
      else loadSessions();
    } catch (e) {}
  }, [activeSession, handleNewSession, loadSessions]);

  useEffect(() => {
    loadSessions();
  }, [loadSessions]);

  return (
    <SessionContext.Provider value={{
      sessions, setSessions,
      activeSession, setActiveSession,
      loadSessions, loadSession,
      handleNewSession, handleDeleteSession,
    }}>
      {children}
    </SessionContext.Provider>
  );
}

export function useSession() {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error('useSession must be used within SessionProvider');
  return ctx;
}
