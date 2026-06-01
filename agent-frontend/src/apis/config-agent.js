/**
 * 配置式智能体 API - 独立Agent简化版
 * Simplified Config Agent API for standalone agent
 *
 * 与管理平台版本前端 API 的差异说明：
 *
 * 1. 【无鉴权】独立Agent无需登录，所有请求均不携带 Authorization / X-User-Id 头。
 *    管理平台使用 createRequest(API_BASE_URLS.AGENT) 统一注入鉴权头。
 *
 * 2. 【相对路径】使用相对路径（/v1、/api/v1），由 vite 代理转发到本地后端。
 *    管理平台使用 API_BASE_URLS.AGENT 指向远端微服务网关。
 *
 * 3. 【精简 CRUD】仅保留 UI 实际使用的函数，以下管理平台函数在独立Agent中不存在：
 *    createConfigAgent, getConfigAgentList, updateConfigAgent, deleteConfigAgent,
 *    getAgentStats, getAgentTemplates, getAgentTemplate, createAgentFromTemplate,
 *    executeAgentSync, getExecutionList, getExecution,
 *    getAvailableLLMs, getAvailableToolLibraries, getAvailableModels, getToolsInLibrary,
 *    getAgentsHealthCheck
 *
 * 4. 【saveSessionMessages】管理平台无此函数；独立Agent UI 有调用，返回 no-op，
 *    实际由后端在每次执行结束时自动保存到进程内存。
 *
 * 5. 【viewSessionFile】管理平台无此函数；独立Agent新增，用于文件文本预览。
 */

import axios from 'axios';
import { APP_BASE } from '../utils/base';

// 运行时动态前缀：挂载在 /hw1stu40/ 时为 '/hw1stu40/v1'，挂载在 / 时为 '/v1'
const BASE_URL = `${APP_BASE}/v1`;

const request = axios.create({
  baseURL: BASE_URL,
  timeout: 300000, // 5分钟超时（支持长时间执行）
});

// ==================== Agent CRUD ====================

/**
 * 获取配置式智能体详情
 *
 * 差异：管理平台调用 GET /agents/config-agents/${agentId}（远端微服务 + 鉴权）
 *       独立Agent调用 GET /v1/agent/config（本地单Agent专属端点，无需 agentId）
 */
export const getConfigAgent = (_agentId) => {
  return request.get(`/agent/config`).then(res => res.data);
};

export const getLLMSettings = () => {
  return axios.get(`${APP_BASE}/api/v1/llm/settings`).then(res => res.data);
};

export const updateLLMSettings = (data) => {
  return axios.put(`${APP_BASE}/api/v1/llm/settings`, data).then(res => res.data);
};

// ==================== Execution ====================

/**
 * 流式执行智能体 (SSE)
 * @param {string} _agentId - 智能体 ID（独立Agent忽略，固定调用本地端点）
 * @param {object} data - 执行数据 { input, session_id, context, files }
 * @returns {Promise<Response>} fetch Response对象
 *
 * 差异：管理平台调用 POST /agents/config-agents/${agentId}/chat/stream
 *       并在 URL query 中传参，同时携带 Bearer token + X-User-Id 头。
 *       独立Agent调用 POST /v1/agent/execute，参数全部在 JSON body 中，无鉴权头。
 */
export const executeAgentStream = (_agentId, data) => {
  return fetch(`${APP_BASE}/v1/agent/execute`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(data),
  });
};

/**
 * 提交工具调用手动确认结果（manual 模式专用）
 * @param {string} confirmationId - SSE 事件中下发的 confirmation_id
 * @param {boolean} confirmed     - true=确认执行, false=拒绝
 *
 * 差异：管理平台调用 POST /agents/tool-confirmations/${id}，confirmed 作为 query param。
 *       独立Agent调用 POST /api/v1/tool-confirmation/${id}，confirmed 在请求 body 中，
 *       与本地 main.py 的 ToolConfirmationRequest 模型对应。
 */
export const submitToolConfirmation = (confirmationId, confirmed) => {
  return axios.post(`${APP_BASE}/api/v1/tool-confirmation/${confirmationId}`, {
    confirmation_id: confirmationId,
    confirmed,
  }).then(res => res.data);
};

// ==================== Sessions ====================

/**
 * 创建会话（后端进程内存存储）
 *
 * 差异：管理平台调用 POST /agents/config-sessions，data 透传（含 project_id 等字段）。
 *       独立Agent只传 name + agent_id，project_id 由 auth.js 返回固定占位值，后端忽略。
 *       返回结构相同：{ session_id, name, status, created_at, last_activity, ... }
 */
export const createSession = (data) => {
  return axios.post(`${APP_BASE}/api/v1/sessions`, {
    name: data.name || '新会话',
    agent_id: data.agent_id,
  }).then(res => res.data);
};

/**
 * 获取会话详情
 * 差异：端点路径不同，逻辑一致。
 */
export const getSession = (sessionId) => {
  return axios.get(`${APP_BASE}/api/v1/sessions/${sessionId}`)
    .then(res => res.data);
};

/**
 * 列出智能体的所有会话
 *
 * 差异：管理平台传 agent_id 作为 query param（多Agent场景过滤）。
 *       独立Agent后端固定返回当前 Agent 的会话，无需传 agent_id。
 *       两者返回值均为会话数组，UI 直接调用 .sort() 处理。
 */
export const getAgentSessions = (_agentId) => {
  return axios.get(`${APP_BASE}/api/v1/sessions`)
    .then(res => res.data);
};

/**
 * 删除会话
 * 差异：端点路径不同，逻辑一致。
 */
export const deleteSession = (sessionId) => {
  return axios.delete(`${APP_BASE}/api/v1/sessions/${sessionId}`)
    .then(res => res.data);
};

/**
 * 获取会话消息（后端存储）
 * 差异：端点路径不同，返回结构相同：[{ role, content, name }, ...]
 */
export const getSessionMessages = (sessionId) => {
  return axios.get(`${APP_BASE}/api/v1/sessions/${sessionId}/messages`)
    .then(res => res.data);
};

/**
 * 保存会话消息（no-op）
 *
 * 差异：管理平台无此函数。独立Agent UI 有调用，但后端在每次执行结束时
 *       自动将消息保存到进程内存（见 main.py save_session_memory），前端无需主动调用。
 */
export const saveSessionMessages = (_sessionId, _messages) => {
  return Promise.resolve();
};

// ==================== File Management ====================

/**
 * 上传文件到会话工作空间（后端存储）
 *
 * 差异：管理平台使用 axios + request 封装（含鉴权头）。
 *       独立Agent使用原生 fetch（无鉴权），后端返回 { file_info: {...} }，
 *       UI 通过 result.file_info || result 兼容取值。
 */
export const uploadSessionFile = (sessionId, file) => {
  const formData = new FormData();
  formData.append('file', file);
  return fetch(`${APP_BASE}/api/v1/sessions/${sessionId}/files`, {
    method: 'POST',
    body: formData,
  }).then(res => {
    if (!res.ok) throw new Error(`上传失败: ${res.status}`);
    return res.json();
  });
};

/**
 * 列出会话工作空间中的所有文件（后端存储）
 *
 * 差异：管理平台 return request({...}) 返回完整响应对象（后端直接返回数组）。
 *       独立Agent后端返回 { files: [...] }，因此需 .then(res => res.data.files || []) 提取数组。
 *       两者最终返回值均为文件信息数组：[{ filename, unique_filename, file_size, ... }]
 */
export const listSessionFiles = (sessionId) => {
  return axios.get(`${APP_BASE}/api/v1/sessions/${sessionId}/files`)
    .then(res => res.data.files || []);
};

/**
 * 下载会话工作空间中的文件，返回 Blob
 *
 * 差异：管理平台使用 fetch + Bearer token + X-User-Id 头。
 *       独立Agent使用原生 fetch，无鉴权头。
 */
export const downloadSessionFile = (sessionId, uniqueFilename) => {
  return fetch(`${APP_BASE}/api/v1/sessions/${sessionId}/files/${encodeURIComponent(uniqueFilename)}`)
    .then(res => {
      if (!res.ok) throw new Error('文件不存在');
      return res.blob();
    });
};

/**
 * 读取文件内容为文本（用于预览）
 *
 * 差异：管理平台无此函数。独立Agent新增，复用下载端点返回文本而非 Blob。
 */
export const viewSessionFile = (sessionId, uniqueFilename) => {
  return fetch(`${APP_BASE}/api/v1/sessions/${sessionId}/files/${encodeURIComponent(uniqueFilename)}`)
    .then(res => {
      if (!res.ok) throw new Error('文件不存在');
      return res.text();
    });
};

/**
 * 删除会话工作空间中的文件
 * 差异：端点路径不同（/api/v1 vs /agents/config-sessions），逻辑一致。
 */
export const deleteSessionFile = (sessionId, uniqueFilename) => {
  return axios.delete(`${APP_BASE}/api/v1/sessions/${sessionId}/files/${encodeURIComponent(uniqueFilename)}`)
    .then(res => res.data);
};
