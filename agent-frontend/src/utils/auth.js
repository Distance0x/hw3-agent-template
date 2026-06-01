/**
 * 认证工具 - 独立Agent简化版
 * Simplified auth utils for standalone agent
 */

/**
 * 获取当前用户信息（简化版）
 */
export const getCurrentUser = () => {
  return {
    username: 'agent-user',
    displayName: '用户',
    userId: 'standalone-user',
  };
};

/**
 * 获取当前项目信息（简化版）
 */
export const getCurrentProject = () => {
  return {
    _id: 'standalone-project',
    name: 'Agent项目',
  };
};

/**
 * 获取访问令牌（独立Agent无需认证）
 */
export const getAccessToken = () => {
  return null;
};
