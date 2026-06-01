import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import AgentDebug from './AgentDebug';
import { APP_BASE } from './utils/base';

/**
 * 独立Agent应用入口
 * Standalone Agent Application Entry
 */
function App() {
  // agentId 固定为 'standalone'，因为这是单一智能体应用
  const AGENT_ID = 'standalone';

  return (
    <BrowserRouter basename={APP_BASE}>
      <Routes>
        <Route path="/" element={<AgentDebug agentId={AGENT_ID} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
