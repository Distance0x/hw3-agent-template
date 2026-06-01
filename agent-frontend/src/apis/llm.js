/**
 * LLM API - 独立Agent简化版
 * Simplified LLM API for standalone agent
 */

/**
 * 获取 LLM 详情
 * 从 Agent Config 中读取 LLM 配置信息（包括 supports_vision）
 */
import { APP_BASE } from '../utils/base';

export const getLLMDetail = async (llmId) => {
  try {
    // 从 Agent Config 获取 LLM 信息
    const response = await fetch(`${APP_BASE}/v1/agent/config`);
    if (!response.ok) {
      throw new Error(`Failed to fetch agent config: ${response.status}`);
    }

    const agentConfig = await response.json();
    const llmConfig = agentConfig.llm_config || {};

    return {
      model_id: llmConfig.model_id || llmId,
      model_name: llmConfig.model_name || '',
      provider: llmConfig.provider || 'openai',
      supports_vision: llmConfig.supports_vision || false, // 从配置中读取
    };
  } catch (error) {
    console.error('Failed to fetch LLM config from agent:', error);
    // 降级：返回默认值
    return {
      model_id: llmId,
      supports_vision: false,
    };
  }
};
