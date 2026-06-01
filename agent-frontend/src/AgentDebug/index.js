/**
 * 智能体调试测试页面
 * Agent Debug and Testing Page
 */

import React, { useState, useEffect, useRef } from 'react';
import ReactMarkdown from 'react-markdown';
import {
  Layout,
  Button,
  Space,
  Input,
  message,
  Spin,
  Typography,
  Upload,
  Tag,
  Tabs,
  Empty,
  Collapse,
  Modal,
  Alert,
  Tooltip,
  Divider,
  Form,
  Image,
  Switch,
} from 'antd';
import {
  SendOutlined,
  PaperClipOutlined,
  PictureOutlined,
  PlusOutlined,
  FileTextOutlined,
  ClockCircleOutlined,
  ToolOutlined,
  RobotOutlined,
  UserOutlined,
  DeleteOutlined,
  MessageOutlined,
  ReloadOutlined,
  DownloadOutlined,
  CheckOutlined,
  CloseOutlined,
  QuestionCircleOutlined,
  ThunderboltOutlined,
  ApiOutlined,
  FolderOutlined,
  RightOutlined,
  SettingOutlined,
} from '@ant-design/icons';
import { getCurrentProject, getCurrentUser } from '../utils/auth';
import { formatBeijingTime } from '../utils/time';
import { getLLMDetail } from '../apis/llm';
import {
  getConfigAgent,
  createSession,
  getSessionMessages,
  executeAgentStream,
  uploadSessionFile,
  listSessionFiles,
  downloadSessionFile,
  deleteSessionFile,
  getAgentSessions,
  deleteSession,
  submitToolConfirmation,
  saveSessionMessages,
  getLLMSettings,
  updateLLMSettings,
} from '../apis/config-agent';
import styles from './index.module.scss';

const { Content } = Layout;
const { Title, Text } = Typography;
const { TextArea } = Input;
const { TabPane } = Tabs;
const { Panel } = Collapse;

const markdownComponents = {
  img: ({ src, alt }) => (
    <span className={styles.markdownImageFrame}>
      <Image
        src={src}
        alt={alt || '图片'}
        className={styles.markdownImage}
        preview={{ mask: '预览图片' }}
      />
      {alt && <span className={styles.markdownImageCaption}>{alt}</span>}
    </span>
  ),
};

const DEFAULT_DEBUG_PROMPTS = [
  { label: '介绍当前配置', prompt: '请介绍你当前的角色、可用工具和适合处理的任务。' },
  { label: '压测推理流程', prompt: '请根据一个复杂任务展示你的推理和执行过程。' },
  { label: '测试工具策略', prompt: '如果需要调用工具，请先说明调用原因和预期结果。' },
];

const AgentDebug = ({ agentId = 'standalone' }) => {
  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);
  const sessionCreatedRef = useRef(false);
  const streamQueueRef = useRef('');
  const streamTimerRef = useRef(null);

  const [agent, setAgent] = useState(null);
  const debugPrompts = (
    Array.isArray(agent?.prompt_config?.debug_prompts) &&
    agent.prompt_config.debug_prompts.length
      ? agent.prompt_config.debug_prompts
      : DEFAULT_DEBUG_PROMPTS
  ).filter((item) => item?.label && item?.prompt);
  const [loading, setLoading] = useState(true);
  const [sessions, setSessions] = useState([]);
  const [currentSession, setCurrentSession] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [uploadedFiles, setUploadedFiles] = useState([]);
  const [sessionHistory, setSessionHistory] = useState([]);
  const [activeTab, setActiveTab] = useState('chat');
  const [llmConfig, setLlmConfig] = useState(null);
  const [visionImages, setVisionImages] = useState([]);
  const [collapsedWorkspaceFolders, setCollapsedWorkspaceFolders] = useState({});
  const [fileMention, setFileMention] = useState({
    open: false,
    query: '',
    start: 0,
    end: 0,
  });
  const [fileMentionActiveIndex, setFileMentionActiveIndex] = useState(0);
  // 正在提交确认的 confirmation_id（用于按钮 loading 状态）
  const [submittingConfirmation, setSubmittingConfirmation] = useState(null);

  const [settingsVisible, setSettingsVisible] = useState(false);
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [settingsForm] = Form.useForm();

  useEffect(() => {
    loadAgent();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agentId]);

  useEffect(() => {
    if (currentSession) {
      if (sessionCreatedRef.current) {
        // 刚创建的新会话，无历史消息，跳过加载
        sessionCreatedRef.current = false;
      } else {
        loadSessionMessages();
      }
      loadSessionFiles();
    }
  }, [currentSession]);

  useEffect(() => {
    if (activeTab === 'history') {
      loadExecutionHistory();
    } else if (activeTab === 'workspace' && currentSession) {
      loadSessionFiles();
    }
  }, [activeTab, currentSession]);

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  useEffect(() => {
    return () => stopStreamDrainer();
  }, []);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  const stopStreamDrainer = () => {
    if (streamTimerRef.current) {
      clearInterval(streamTimerRef.current);
      streamTimerRef.current = null;
    }
  };

  const enqueueAssistantText = (text) => {
    if (!text) return;
    streamQueueRef.current += text;
    if (streamTimerRef.current) return;

    streamTimerRef.current = setInterval(() => {
      const next = streamQueueRef.current.slice(0, 4);
      streamQueueRef.current = streamQueueRef.current.slice(4);

      if (!next) {
        stopStreamDrainer();
        return;
      }

      setMessages(prevMessages => {
        const newMessages = [...prevMessages];
        const lastIdx = newMessages.length - 1;
        if (lastIdx >= 0 && newMessages[lastIdx].role === 'assistant') {
          const lastMsg = { ...newMessages[lastIdx] };
          newMessages[lastIdx] = lastMsg;
          lastMsg.content = `${lastMsg.content || ''}${next}`;
        }
        return newMessages;
      });
    }, 24);
  };

  // 检查智能体是否已配置
  const isAgentConfigured = () => {
    if (!agent) return false;
    // 检查是否有 LLM 配置
    const hasLLMConfig = agent.llm_config && agent.llm_config.model_id;
    // 检查是否有 Prompt 配置
    const hasPromptConfig = agent.prompt_config &&
      (agent.prompt_config.system_prompt || agent.prompt_config.user_prompt_template);

    return hasLLMConfig && hasPromptConfig;
  };

  const loadAgent = async () => {
    setLoading(true);
    try {
      const data = await getConfigAgent(agentId);
      setAgent(data);
      // 加载LLM配置以检查是否支持Vision
      if (data.llm_config && data.llm_config.model_id) {
        try {
          const llm = await getLLMDetail(data.llm_config.model_id);
          setLlmConfig(llm);
        } catch (error) {
          console.warn('加载LLM配置失败', error);
        }
      }
      // 不自动创建会话，等待用户发送第一条消息
    } catch (error) {
      message.error('加载智能体失败');
      console.error(error);
    } finally {
      setLoading(false);
    }
  };

  const openSettingsModal = async () => {
    setSettingsVisible(true);
    try {
      const data = await getLLMSettings();
      settingsForm.setFieldsValue({
        base_url: data.base_url || 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        api_key: '',
        model: data.model || 'qwen3.6-plus',
        temperature: data.temperature ?? 0.7,
        max_tokens: data.max_tokens ?? 4096,
        top_p: data.top_p ?? 1.0,
        supports_vision: !!data.supports_vision,
        enable_thinking: data.enable_thinking !== false,
      });
    } catch (e) {
      message.error('加载模型配置失败');
    }
  };

  const handleSettingsSubmit = async () => {
    try {
      const values = await settingsForm.validateFields();
      setSettingsSaving(true);
      const payload = {
        base_url: values.base_url,
        api_key: values.api_key || undefined,
        model: values.model,
        temperature: Number(values.temperature),
        max_tokens: Number(values.max_tokens),
        top_p: values.top_p === '' || values.top_p === undefined ? null : Number(values.top_p),
        supports_vision: !!values.supports_vision,
        enable_thinking: !!values.enable_thinking,
      };
      const updated = await updateLLMSettings(payload);
      setLlmConfig({
        model_id: updated.model,
        model_name: updated.model,
        provider: 'openai-compatible',
        supports_vision: updated.supports_vision,
      });
      setAgent(prev => prev ? ({
        ...prev,
        llm_config: {
          ...prev.llm_config,
          provider: 'openai-compatible',
          model_id: updated.model,
          model_name: updated.model,
          temperature: updated.temperature,
          max_tokens: updated.max_tokens,
          supports_vision: updated.supports_vision,
        }
      }) : prev);
      message.success('模型配置已保存');
      setSettingsVisible(false);
      settingsForm.setFieldValue('api_key', '');
    } catch (e) {
      if (!e?.errorFields) {
        message.error(e?.response?.data?.detail || '保存模型配置失败');
      }
    } finally {
      setSettingsSaving(false);
    }
  };

  const handleCreateSession = async (name = null) => {
    const project = getCurrentProject();
    try {
      const session = await createSession({
        agent_id: agentId,
        project_id: project._id,
        name: name,
      });
      setSessions([session, ...sessions]);
      // 新建会话无历史消息，跳过 loadSessionMessages
      sessionCreatedRef.current = true;
      setCurrentSession(session);
      return session;
    } catch (error) {
      message.error('创建会话失败');
      return null;
    }
  };

  const findToolCallIndex = (toolCalls = [], data = {}, statuses = []) => {
    if (data.tool_call_id) {
      const byId = toolCalls.findIndex(t => t.tool_call_id === data.tool_call_id);
      if (byId >= 0) return byId;
    }
    if (data.confirmation_id) {
      const byConfirmation = toolCalls.findIndex(t => t.confirmation_id === data.confirmation_id);
      if (byConfirmation >= 0) return byConfirmation;
    }
    return toolCalls.findIndex(t =>
      t.tool_name === data.tool_name && (!statuses.length || statuses.includes(t.status))
    );
  };

  // 将会话记忆中的扁平消息列表分组为对话轮次
  // 重建执行步骤和工具调用，使历史视图与实时对话一致
  const groupMessagesIntoTurns = (flatMessages) => {
    const turns = [];
    let i = 0;

    while (i < flatMessages.length) {
      const msg = flatMessages[i];

      if (msg.role === 'system') { i++; continue; }

      if (msg.role === 'user') {
        // 跳过反思模式的内部改进提示（不作为用户消息显示）
        if (msg.metadata?.type === 'reflexion_improvement_prompt') { i++; continue; }
        turns.push({ ...msg });
        i++;
        continue;
      }

      if (msg.role === 'assistant' || msg.role === 'tool') {
        // 收集该用户轮次下的所有 assistant/tool 消息
        // 跨越反思改进提示（内部 user 消息），直到遇到真实 user 消息
        const allMsgs = []; // [{msg, tools: []}]
        let currentAssistant = null;

        while (i < flatMessages.length) {
          const m = flatMessages[i];
          if (m.role === 'system') { i++; continue; }
          // 跳过反思改进提示，但不中断收集
          if (m.role === 'user' && m.metadata?.type === 'reflexion_improvement_prompt') { i++; continue; }
          // 遇到真实 user 消息，结束本轮收集
          if (m.role === 'user') break;
          if (m.role === 'assistant') {
            currentAssistant = { msg: m, tools: [], owner_index: allMsgs.length };
            allMsgs.push(currentAssistant);
          } else if (m.role === 'tool' && currentAssistant) {
            currentAssistant.tools.push(m);
          }
          i++;
        }

        if (allMsgs.length === 0) continue;

        const finalIteration = allMsgs[allMsgs.length - 1];
        // 从 assistant 消息 content 中解析 TOOL_CALL 块，提取参数
        const extractToolCallDefs = (content) => {
          if (!content || typeof content !== 'string') return [];
          const results = [];
          const regex = /TOOL_CALL:\s*(\{(?:[^{}]|\{[^{}]*\})*\})/g;
          let match;
          while ((match = regex.exec(content)) !== null) {
            try {
              const parsed = JSON.parse(match[1]);
              results.push({ name: parsed.name || '', arguments: parsed.arguments || {} });
            } catch (e) {}
          }
          return results;
        };
        const tool_calls = allMsgs.flatMap(it => {
          const defs = extractToolCallDefs(typeof it.msg.content === 'string' ? it.msg.content : '');
          return it.tools.map((m, idx) => {
            let result;
            try { result = JSON.parse(m.content); } catch (e) { result = m.content; }
            const def = defs.find(d => d.name === (m.name || '')) || defs[idx] || {};
            return {
              tool_call_id: `history_tool_${it.owner_index}_${idx}`,
              owner_index: it.owner_index,
              tool_name: m.name || '工具',
              arguments: def.arguments || {},
              result,
              status: 'completed',
            };
          });
        });
        const getOwnerToolCalls = (it) => tool_calls.filter((tool) => tool.owner_index === it.owner_index);

        // 检测模式
        const hasMeta = allMsgs.some(it => it.msg.metadata?.iteration !== undefined);
        const isReflexion = hasMeta && allMsgs.some(it => it.msg.metadata?.reflexion_enabled);
        const isPlanAndExecute = !hasMeta && allMsgs.some(it => it.msg.metadata?.type && it.msg.metadata.type !== 'cot');
        const isCoT = !hasMeta && allMsgs.some(it => it.msg.metadata?.strategy === 'cot');

        if (isPlanAndExecute) {
          // Plan-and-Execute：按 metadata.type 重建 planContent / subtaskContents / content
          const planMsg = allMsgs.find(it => it.msg.metadata?.type === 'planning');
          const subtaskMsgs = allMsgs.filter(it => it.msg.metadata?.type === 'subtask');
          const finalMsg = allMsgs.find(it => it.msg.metadata?.type === 'final') || finalIteration;

          // 合成执行步骤（对应实时的 step_start/step_complete 事件）
          const paeSteps = [
            {
              step_id: 'planning',
              name: '制定执行计划',
              status: 'completed',
              description: '计划已制定，开始执行',
            },
            {
              step_id: 'execution',
              name: '执行任务',
              status: 'completed',
              description: '任务执行完成',
              tool_names: tool_calls.map((tool) => getToolDisplayName(tool)),
              tool_call_ids: tool_calls.map((tool) => tool.tool_call_id),
            },
          ];

          turns.push({
            role: 'assistant',
            content: finalMsg.msg.content,
            timestamp: finalMsg.msg.timestamp,
            steps: paeSteps,
            planContent: planMsg?.msg.content,
            subtaskContents: subtaskMsgs.length > 0 ? subtaskMsgs.map(it => it.msg.content) : undefined,
            tool_calls: tool_calls.length > 0 ? tool_calls : undefined,
          });

        } else if (isCoT) {
          // CoT 模式：合成单个思维链步骤
          turns.push({
            role: 'assistant',
            content: finalIteration.msg.content,
            timestamp: finalIteration.msg.timestamp,
            steps: [{
              step_id: 'chain_of_thought',
              name: 'chain_of_thought',
              status: 'completed',
              description: '',
            }],
          });

        } else if (isReflexion) {
          // Reflexion 模式：完整重建分层步骤
          // 按 reflection_round 分组（undefined/1 = 第一轮）
          const reactRounds = new Map();
          for (const it of allMsgs) {
            const roundKey = it.msg.metadata?.reflection_round || 1;
            if (!reactRounds.has(roundKey)) reactRounds.set(roundKey, []);
            reactRounds.get(roundKey).push(it);
          }
          const roundNumbers = [...reactRounds.keys()].sort((a, b) => a - b);
          const steps = [];

          for (let r = 0; r < roundNumbers.length; r++) {
            const roundNum = roundNumbers[r];
            const roundIterations = reactRounds.get(roundNum);
            const hasNextRound = r < roundNumbers.length - 1;

            // 外层 ReAct 阶段步骤
            steps.push({
              step_id: `phase_${roundNum}`,
              name: r === 0 ? 'ReAct 推理' : `改进轮 ${roundNum} - ReAct 推理`,
              status: 'completed',
              description: 'ReAct 推理完成',
            });

            // 每轮内部迭代步骤
            for (let idx = 0; idx < roundIterations.length; idx++) {
              const it = roundIterations[idx];
              const iterNum = it.msg.metadata?.iteration || (idx + 1);
              const isFinal = it.msg.metadata?.is_final_iteration;
              const iterToolCalls = getOwnerToolCalls(it);
              steps.push({
                step_id: `iter_${roundNum}_${iterNum}`,
                name: `第 ${iterNum} 轮推理`,
                status: 'completed',
                description: isFinal
                  ? (it.msg.content?.slice(0, 150) || '已生成回答')
                  : buildToolStepDescription(iterToolCalls),
                tool_names: iterToolCalls.map((tool) => getToolDisplayName(tool)),
                tool_call_ids: iterToolCalls.map((tool) => tool.tool_call_id),
              });
            }

            // 反思评估步骤
            steps.push({
              step_id: `eval_${roundNum}`,
              name: `反思评估（第 ${roundNum} 轮）`,
              status: 'completed',
              description: hasNextRound ? '需要改进' : '答案已达标',
            });

            // 反思完成步骤（仅最后一轮）
            if (!hasNextRound) {
              steps.push({
                step_id: `complete_${roundNum}`,
                name: '反思完成',
                status: 'completed',
                description: '答案质量符合要求，无需进一步改进',
              });
            }
          }

          turns.push({
            role: 'assistant',
            content: finalIteration.msg.content,
            timestamp: finalIteration.msg.timestamp,
            steps,
            tool_calls: tool_calls.length > 0 ? tool_calls : undefined,
          });

        } else if (hasMeta) {
          // 标准 ReAct（有 metadata，无反思）
          const hasIterations = allMsgs.length > 1 || tool_calls.length > 0;
          const steps = hasIterations ? allMsgs.map((it, idx) => {
            const iterNum = it.msg.metadata?.iteration || (idx + 1);
            const isFinal = it.msg.metadata?.is_final_iteration;
            const iterToolCalls = getOwnerToolCalls(it);
            return {
              step_id: `react_iter_${iterNum}`,
              name: `第 ${iterNum} 轮推理`,
              status: 'completed',
              description: isFinal
                ? (it.msg.content?.slice(0, 150) || '已生成回答')
                : buildToolStepDescription(iterToolCalls),
              tool_names: iterToolCalls.map((tool) => getToolDisplayName(tool)),
              tool_call_ids: iterToolCalls.map((tool) => tool.tool_call_id),
            };
          }) : [];

          turns.push({
            role: 'assistant',
            content: finalIteration.msg.content,
            timestamp: finalIteration.msg.timestamp,
            steps: steps.length > 0 ? steps : undefined,
            tool_calls: tool_calls.length > 0 ? tool_calls : undefined,
          });

        } else {
          // 旧格式兼容（无 metadata）
          const hasMultipleIterations = allMsgs.length > 1 || tool_calls.length > 0;
          const steps = hasMultipleIterations ? allMsgs.map((it, idx) => {
            const iterToolCalls = getOwnerToolCalls(it);
            return {
              step_id: `history_iter_${idx + 1}`,
              name: `第 ${idx + 1} 轮推理`,
              status: 'completed',
              description: idx < allMsgs.length - 1
                ? buildToolStepDescription(iterToolCalls)
                : (it.msg.content?.slice(0, 150) || '已生成回答'),
              tool_names: iterToolCalls.map((tool) => getToolDisplayName(tool)),
              tool_call_ids: iterToolCalls.map((tool) => tool.tool_call_id),
            };
          }) : [];

          turns.push({
            role: 'assistant',
            content: finalIteration.msg.content,
            timestamp: finalIteration.msg.timestamp,
            steps,
            tool_calls: tool_calls.length > 0 ? tool_calls : undefined,
          });
        }
      } else {
        i++;
      }
    }

    return turns;
  };

  const loadSessionMessages = async () => {
    try {
      const data = await getSessionMessages(currentSession.session_id);
      setMessages(groupMessagesIntoTurns(data));
    } catch (error) {
      console.error('加载消息失败', error);
    }
  };

  const loadSessionFiles = async () => {
    try {
      const files = await listSessionFiles(currentSession.session_id);
      setUploadedFiles((files || []).filter((file) => !isInternalWorkspaceFile(file)));
    } catch (error) {
      console.error('加载文件失败', error);
    }
  };

  const loadExecutionHistory = async () => {
    try {
      const sessions = await getAgentSessions(agentId);
      // Sort by last_activity descending
      const sortedSessions = sessions.sort((a, b) =>
        new Date(b.last_activity) - new Date(a.last_activity)
      );
      setSessionHistory(sortedSessions);
    } catch (error) {
      console.error('加载会话历史失败', error);
    }
  };

  const handleDeleteSession = async (sessionId) => {
    try {
      await deleteSession(sessionId);
      message.success('会话已删除');
      loadExecutionHistory(); // Reload the list
      // If deleted session is current session, clear it
      if (currentSession && currentSession.session_id === sessionId) {
        setCurrentSession(null);
        setMessages([]);
        setUploadedFiles([]);
      }
    } catch (error) {
      console.error('删除会话失败', error);
      message.error('删除会话失败');
    }
  };

  const handleContinueSession = (session) => {
    setCurrentSession(session);
    setActiveTab('chat');
    message.success('已切换到该会话，可以继续对话');
  };

  const handleSendMessage = async () => {
    const hasImages = visionImages.length > 0;
    if (!input.trim() && !hasImages) {
      message.warning('请输入消息内容');
      return;
    }

    // 第一条消息时自动创建会话，取前30字作为会话名
    let activeSession = currentSession;
    if (!activeSession) {
      const sessionName = input.trim().substring(0, 30) || visionImages[0]?.name?.substring(0, 30) || '图片对话';
      activeSession = await handleCreateSession(sessionName);
      if (!activeSession) return;
    }

    // 构造用户消息（支持多模态）
    let messageContent;

    if (hasImages) {
      if (llmConfig && llmConfig.supports_vision === false) {
        message.warning('当前模型配置未标记支持视觉，将继续发送图片；如模型不支持会由后端返回错误');
      }
      // 多模态消息格式
      messageContent = [
        { type: 'text', text: input },
        ...visionImages.map(img => ({
          type: 'image_url',
          image_url: { url: img.data }
        }))
      ];
    } else {
      // 纯文本消息
      messageContent = input;
    }

    const userMessage = {
      role: 'user',
      content: messageContent,
      timestamp: new Date().toISOString(),
      attachments: getMentionedFilesFromContent(messageContent),
      visionImages: hasImages ? [...visionImages] : undefined,
    };

    setMessages(prev => [...prev, userMessage]);
    setInput('');
    setVisionImages([]); // 清空已上传的图片
    setSending(true);
    stopStreamDrainer();
    streamQueueRef.current = '';

    const assistantMessage = {
      role: 'assistant',
      content: '',
      timestamp: new Date().toISOString(),
      steps: [],
      executing: true,
    };
    setMessages(prevMessages => [...prevMessages, assistantMessage]);

    try {
      // 调用 SSE 流式接口
      const response = await executeAgentStream(agentId, {
        input: input,
        session_id: activeSession.session_id,
        context: {},
        files: uploadedFiles,
        message_content: messageContent, // 传递多模态内容
      });

      // 处理 SSE 流（带缓冲区，正确解析 event/data 格式）
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      let currentEvent = null;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop(); // 保留最后一个不完整的行

        for (const line of lines) {
          if (line.startsWith('event: ')) {
            currentEvent = line.slice(7).trim();
          } else if (line.startsWith('data: ')) {
            try {
              const data = JSON.parse(line.slice(6));
              const eventType = currentEvent || data.type;

              if (eventType === 'execution_start') {
                // execution_start event received
              } else if (eventType === 'step_start') {
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  const steps = lastMsg.steps || [];
                  // 防止 React StrictMode 双重调用导致重复
                  if (!steps.some(s => s.step_id === data.step_id)) {
                    lastMsg.steps = [...steps, {
                      step_id: data.step_id,
                      name: data.name || data.step_type || '执行步骤',
                      description: '',
                      status: 'running',
                      step_type: data.step_type,
                    }];
                  }
                  return newMessages;
                });
              } else if (eventType === 'step_complete') {
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  const steps = lastMsg.steps || [];
                  if (steps.some(s => s.step_id && s.step_id === data.step_id)) {
                    lastMsg.steps = steps.map(s =>
                      (s.step_id && s.step_id === data.step_id)
                        ? {
                          ...s,
                          status: 'completed',
                          description: data.description || s.description,
                          step_type: data.step_type || s.step_type,
                          tool_names: data.tool_names || s.tool_names,
                          tool_call_ids: data.tool_call_ids || s.tool_call_ids,
                        }
                        : s
                    );
                  } else {
                    // Fallback: 更新最后一个 running 的 step
                    let found = false;
                    lastMsg.steps = [...steps].reverse().map(s => {
                      if (!found && s.status === 'running') {
                        found = true;
                        return {
                          ...s,
                          status: 'completed',
                          description: data.description || s.description,
                          step_type: data.step_type || s.step_type,
                          tool_names: data.tool_names || s.tool_names,
                          tool_call_ids: data.tool_call_ids || s.tool_call_ids,
                        };
                      }
                      return s;
                    }).reverse();
                  }
                  return newMessages;
                });
              } else if (eventType === 'step_error') {
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  const steps = lastMsg.steps || [];
                  if (data.step_id && steps.some(s => s.step_id === data.step_id)) {
                    lastMsg.steps = steps.map(s =>
                      s.step_id === data.step_id
                        ? { ...s, status: 'failed', description: data.error || '步骤执行失败' }
                        : s
                    );
                  } else {
                    lastMsg.steps = [...steps, {
                      step_id: data.step_id || `err_${Date.now()}`,
                      name: '执行错误',
                      description: data.error || '步骤执行失败',
                      status: 'failed',
                    }];
                  }
                  return newMessages;
                });
              } else if (eventType === 'llm_response_chunk') {
                const tokenText = data.content || data.token || '';
                if (tokenText) {
                  enqueueAssistantText(tokenText);
                  setMessages(prevMessages => {
                    const newMessages = [...prevMessages];
                    const lastIdx = newMessages.length - 1;
                    const lastMsg = { ...newMessages[lastIdx] };
                    newMessages[lastIdx] = lastMsg;
                    const steps = [...(lastMsg.steps || [])];
                    const targetStepId = data.step_id;
                    let targetIdx = targetStepId
                      ? steps.findIndex(step => step.step_id === targetStepId)
                      : -1;

                    if (targetIdx < 0) {
                      targetIdx = steps.length - 1;
                    }

                    if (targetIdx >= 0) {
                      steps[targetIdx] = {
                        ...steps[targetIdx],
                        status: steps[targetIdx].status === 'completed' ? 'completed' : 'running',
                        streamContent: `${steps[targetIdx].streamContent || ''}${tokenText}`,
                      };
                    } else {
                      steps.push({
                        step_id: data.step_id || `llm_stream_${Date.now()}`,
                        name: '模型流式输出',
                        description: '',
                        status: 'running',
                        step_type: data.step_type || 'llm_stream',
                        streamContent: tokenText,
                      });
                    }

                    lastMsg.steps = steps;
                    return newMessages;
                  });
                }
              } else if (eventType === 'llm_response') {
                // is_internal=True 表示规划/中间过程响应，不覆盖主内容
                // 但如果是规划阶段，将计划内容存到 planContent 供气泡展示
                const content = data.content || data.response?.content || '';
                if (content) {
                  if (data.is_internal && data.step_type === 'planning') {
                    // 存为计划内容，不设为主内容
                    setMessages(prevMessages => {
                      const newMessages = [...prevMessages];
                      const lastIdx = newMessages.length - 1;
                      const lastMsg = { ...newMessages[lastIdx] };
                      newMessages[lastIdx] = lastMsg;
                      lastMsg.planContent = content;
                      return newMessages;
                    });
                  } else if (data.is_internal && data.step_type === 'execution') {
                    // 子任务执行中间结果，追加到 subtaskContents 数组
                    setMessages(prevMessages => {
                      const newMessages = [...prevMessages];
                      const lastIdx = newMessages.length - 1;
                      const lastMsg = { ...newMessages[lastIdx] };
                      newMessages[lastIdx] = lastMsg;
                      lastMsg.subtaskContents = [...(lastMsg.subtaskContents || []), content];
                      return newMessages;
                    });
                  } else if (!data.is_internal) {
                    // 非最终的模型响应落到执行步骤里，最终气泡只吃 execution_complete.final_answer
                    setMessages(prevMessages => {
                      const newMessages = [...prevMessages];
                      const lastIdx = newMessages.length - 1;
                      const lastMsg = { ...newMessages[lastIdx] };
                      newMessages[lastIdx] = lastMsg;
                      if (lastMsg.content) {
                        return newMessages;
                      }
                      const steps = [...(lastMsg.steps || [])];
                      const targetStepId = data.step_id;
                      let targetIdx = targetStepId
                        ? steps.findIndex(step => step.step_id === targetStepId)
                        : -1;
                      if (targetIdx < 0) targetIdx = steps.length - 1;

                      if (targetIdx >= 0) {
                        steps[targetIdx] = {
                          ...steps[targetIdx],
                          llmContent: content,
                          step_type: data.step_type || steps[targetIdx].step_type,
                        };
                      } else {
                        steps.push({
                          step_id: data.step_id || `llm_response_${Date.now()}`,
                          name: '模型响应',
                          description: '',
                          status: 'completed',
                          step_type: data.step_type || 'llm_response',
                          llmContent: content,
                        });
                      }
                      lastMsg.steps = steps;
                      return newMessages;
                    });
                  }
                }
              } else if (eventType === 'tool_call_pending_confirmation') {
                // 手动模式：将待确认工具添加到列表（包含 confirmation_id）
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  lastMsg.tool_calls = [
                    ...(lastMsg.tool_calls || []),
                    { ...data, status: 'pending_confirmation' },
                  ];
                  return newMessages;
                });
              } else if (eventType === 'tool_call_confirmation_rejected') {
                // 用户拒绝：更新对应条目状态
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  const toolCalls = lastMsg.tool_calls || [];
                  const targetIdx = findToolCallIndex(toolCalls, data, ['pending_confirmation', 'running']);
                  lastMsg.tool_calls = toolCalls.map((t, i) =>
                    i === targetIdx ? { ...t, ...data, status: 'rejected' } : t
                  );
                  return newMessages;
                });
              } else if (eventType === 'tool_call_start') {
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  // 若已有同名待确认条目（手动确认通过后），原地更新而非新增
                  const toolCalls = lastMsg.tool_calls || [];
                  const pendingIdx = findToolCallIndex(toolCalls, data, ['pending_confirmation']);
                  if (pendingIdx >= 0) {
                    lastMsg.tool_calls = toolCalls.map((t, i) =>
                      i === pendingIdx ? { ...t, ...data, status: 'running' } : t
                    );
                  } else {
                    lastMsg.tool_calls = [...toolCalls, { ...data, status: 'running' }];
                  }
                  return newMessages;
                });
              } else if (eventType === 'tool_call_complete') {
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  const toolCalls = lastMsg.tool_calls || [];
                  const targetIdx = findToolCallIndex(toolCalls, data, ['running', 'pending_confirmation']);
                  lastMsg.tool_calls = targetIdx >= 0
                    ? toolCalls.map((t, i) => i === targetIdx ? { ...t, ...data, result: data.result, status: 'completed' } : t)
                    : [...toolCalls, { ...data, result: data.result, status: 'completed' }];
                  return newMessages;
                });
              } else if (eventType === 'tool_call_error') {
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  const toolCalls = lastMsg.tool_calls || [];
                  const targetIdx = findToolCallIndex(toolCalls, data, ['running', 'pending_confirmation']);
                  lastMsg.tool_calls = targetIdx >= 0
                    ? toolCalls.map((t, i) => i === targetIdx ? { ...t, ...data, error: data.error, status: 'failed' } : t)
                    : [...toolCalls, { ...data, error: data.error, status: 'failed' }];
                  return newMessages;
                });
              } else if (eventType === 'execution_complete') {
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  if (!lastMsg.content && (data.final_answer || data.content)) {
                    lastMsg.content = data.final_answer || data.content;
                  }
                  lastMsg.executing = false;
                  return newMessages;
                });
              } else if (eventType === 'execution_error') {
                message.error(`执行出错: ${data.error || data.message || '未知错误'}`);
                setMessages(prevMessages => {
                  const newMessages = [...prevMessages];
                  const lastIdx = newMessages.length - 1;
                  const lastMsg = { ...newMessages[lastIdx] };
                  newMessages[lastIdx] = lastMsg;
                  lastMsg.executing = false;
                  return newMessages;
                });
              }

              currentEvent = null;
            } catch (e) {
              console.error('解析 SSE 数据失败:', e);
            }
          } else if (line === '') {
            currentEvent = null;
          }
        }
      }
    } catch (error) {
      message.error('发送消息失败');
      console.error(error);
    } finally {
      setSending(false);
      // 确保执行状态被清除并保存消息
      setMessages(prevMessages => {
        const newMessages = [...prevMessages];
        const lastIdx = newMessages.length - 1;
        if (lastIdx >= 0 && newMessages[lastIdx].role === 'assistant') {
          const lastMsg = { ...newMessages[lastIdx] };
          newMessages[lastIdx] = lastMsg;
          lastMsg.executing = false;
        }

        // 保存消息到localStorage（需要将消息转换为扁平格式）
        if (activeSession) {
          const flatMessages = newMessages.map(msg => ({
            role: msg.role,
            content: msg.content,
            timestamp: msg.timestamp,
          }));
          saveSessionMessages(activeSession.session_id, flatMessages);
        }

        return newMessages;
      });
      // 发送成功后清空已上传的文件列表
      setUploadedFiles([]);
    }
  };

  const handleFileUpload = async ({ file }) => {
    // 上传文件时如果还没有会话，自动创建
    let activeSession = currentSession;
    if (!activeSession) {
      activeSession = await handleCreateSession(`文件: ${file.name}`.substring(0, 30));
      if (!activeSession) return;
    }

    try {
      const result = await uploadSessionFile(activeSession.session_id, file);
      // 后端返回 { message, file_info }，我们需要 file_info
      const fileInfo = result.file_info || result;
      setUploadedFiles([...uploadedFiles, fileInfo]);
      message.success(`文件 "${file.name}" 已上传到工作空间`);
    } catch (error) {
      message.error('文件上传失败');
    }
  };

  const getWorkspaceFilePath = (file) => {
    const rawPath = file?.relative_path || file?.unique_filename || file?.filename || '';
    return String(rawPath).replace(/\\/g, '/').replace(/^\/+/, '');
  };

  const isInternalWorkspaceFile = (file) => {
    return getWorkspaceFilePath(file).split('/').some((part) => part.startsWith('.'));
  };

  const getWorkspaceFileParts = (file) => {
    const pathParts = getWorkspaceFilePath(file).split('/').filter(Boolean);
    const fallbackName = file?.filename || file?.unique_filename || '未命名文件';
    const fileName = pathParts.length > 0 ? pathParts[pathParts.length - 1] : fallbackName;
    return {
      fileName,
      folders: pathParts.slice(0, -1),
      fullPath: pathParts.length > 0 ? pathParts.join('/') : fallbackName,
    };
  };

  const getMentionedFilesFromContent = (content) => {
    const text = Array.isArray(content)
      ? content
        .filter((item) => item?.type === 'text')
        .map((item) => item.text || '')
        .join('\n')
      : String(content || '');
    const mentionedFiles = uploadedFiles.filter((file) => {
      const { fileName, fullPath } = getWorkspaceFileParts(file);
      const legacyName = file?.filename || '';
      return text.includes(`[文件: ${fullPath}]`) ||
        text.includes(`[文件: ${fileName}]`) ||
        (legacyName && text.includes(`[文件: ${legacyName}]`));
    });
    return mentionedFiles.length > 0 ? mentionedFiles : undefined;
  };

  const closeFileMention = () => {
    setFileMention((prev) => ({ ...prev, open: false, query: '' }));
    setFileMentionActiveIndex(0);
  };

  const updateFileMentionFromInput = (value, cursorPosition) => {
    if (!uploadedFiles.length) {
      closeFileMention();
      return;
    }

    const cursor = Number.isInteger(cursorPosition) ? cursorPosition : value.length;
    const beforeCursor = value.slice(0, cursor);
    const slashIndex = beforeCursor.lastIndexOf('/');
    if (slashIndex < 0) {
      closeFileMention();
      return;
    }

    const previousChar = slashIndex === 0 ? '' : beforeCursor[slashIndex - 1];
    const query = beforeCursor.slice(slashIndex + 1);
    const isCommandToken = slashIndex === 0 || /\s/.test(previousChar);
    if (!isCommandToken || /\s/.test(query)) {
      closeFileMention();
      return;
    }

    setFileMention({
      open: true,
      query,
      start: slashIndex,
      end: cursor,
    });
    setFileMentionActiveIndex(0);
  };

  const getFileMentionOptions = () => {
    const keyword = fileMention.query.trim().toLowerCase();
    return uploadedFiles
      .filter((file) => {
        const { fileName, fullPath } = getWorkspaceFileParts(file);
        const searchable = `${fileName} ${fullPath} ${file.mime_type || ''}`.toLowerCase();
        return !keyword || searchable.includes(keyword);
      })
      .slice(0, 8);
  };

  const insertFileMention = (file, replaceActiveToken = false) => {
    const { fullPath } = getWorkspaceFileParts(file);
    const mention = `[文件: ${fullPath}] `;
    const textArea = inputRef.current?.resizableTextArea?.textArea;
    const caret = textArea?.selectionStart ?? input.length;
    const start = replaceActiveToken && fileMention.open ? fileMention.start : caret;
    const end = replaceActiveToken && fileMention.open ? fileMention.end : caret;
    const nextInput = `${input.slice(0, start)}${mention}${input.slice(end)}`;

    setInput(nextInput);
    closeFileMention();

    window.setTimeout(() => {
      const nextCaret = start + mention.length;
      const nextTextArea = inputRef.current?.resizableTextArea?.textArea;
      nextTextArea?.focus();
      nextTextArea?.setSelectionRange(nextCaret, nextCaret);
    }, 0);
  };

  const handleMentionFile = (file) => {
    insertFileMention(file, false);
    setActiveTab('chat');
  };

  const handleInputChange = (e) => {
    const nextValue = e.target.value;
    setInput(nextValue);
    updateFileMentionFromInput(nextValue, e.target.selectionStart);
  };

  const handleInputCursorActivity = (e) => {
    updateFileMentionFromInput(e.target.value, e.target.selectionStart);
  };

  const handleInputKeyDown = (e) => {
    if (!fileMention.open) return;

    const options = getFileMentionOptions();
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setFileMentionActiveIndex((index) => (options.length ? (index + 1) % options.length : 0));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setFileMentionActiveIndex((index) => (options.length ? (index - 1 + options.length) % options.length : 0));
    } else if ((e.key === 'Enter' || e.key === 'Tab') && options.length > 0) {
      e.preventDefault();
      insertFileMention(options[fileMentionActiveIndex] || options[0], true);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      closeFileMention();
    }
  };

  const toggleWorkspaceFolder = (folderPath) => {
    setCollapsedWorkspaceFolders((prev) => ({
      ...prev,
      [folderPath]: !prev[folderPath],
    }));
  };

  const formatFileSize = (size) => {
    const bytes = Number(size || 0);
    if (bytes >= 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
    if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
    return `${(bytes / 1024).toFixed(2)} KB`;
  };

  const buildWorkspaceFileTree = (files) => {
    const root = { name: 'root', folders: new Map(), files: [] };

    files.forEach((file) => {
      const { folders } = getWorkspaceFileParts(file);
      let current = root;
      folders.forEach((folderName) => {
        if (!current.folders.has(folderName)) {
          current.folders.set(folderName, { name: folderName, folders: new Map(), files: [] });
        }
        current = current.folders.get(folderName);
      });
      current.files.push(file);
    });

    return root;
  };

  const countTreeFiles = (node) => {
    let count = node.files.length;
    node.folders.forEach((child) => {
      count += countTreeFiles(child);
    });
    return count;
  };

  const renderWorkspaceFileItem = (file, depth = 0) => {
    const { fileName, folders, fullPath } = getWorkspaceFileParts(file);
    const uploadedTime = formatBeijingTime(file.uploaded_at || file.modified_at || file.created_at);

    return (
      <div
        key={file.unique_filename || fullPath}
        className={styles.workspaceFileItem}
        style={{ '--depth': depth }}
      >
        <div className={styles.workspaceFileIcon}>
          <FileTextOutlined />
        </div>
        <div className={styles.workspaceFileContent}>
          <div className={styles.workspaceFileTopline}>
            <Tooltip title={fullPath}>
              <strong>{fileName}</strong>
            </Tooltip>
            {folders.length > 0 && <Tag className={styles.folderTag}>子目录</Tag>}
          </div>
          {folders.length > 0 && (
            <Tooltip title={fullPath}>
              <div className={styles.workspaceFilePath}>
                {folders.map((folder, index) => (
                  <React.Fragment key={`${folder}-${index}`}>
                    <span>{folder}</span>
                    {index < folders.length - 1 && <em>/</em>}
                  </React.Fragment>
                ))}
              </div>
            </Tooltip>
          )}
          <div className={styles.workspaceFileMeta}>
            <span>大小 {formatFileSize(file.file_size)}</span>
            <span>时间 {uploadedTime}</span>
            {file.mime_type && <span>类型 {file.mime_type}</span>}
            {file.file_id && <span>ID {file.file_id}</span>}
          </div>
        </div>
        <div className={styles.workspaceFileActions}>
          <Tooltip title="插入引用">
            <Button type="text" icon={<MessageOutlined />} onClick={() => handleMentionFile(file)} />
          </Tooltip>
          <Tooltip title="下载">
            <Button type="text" icon={<DownloadOutlined />} onClick={() => handleDownloadFile(file)} />
          </Tooltip>
          <Tooltip title="删除">
            <Button
              type="text"
              danger
              icon={<DeleteOutlined />}
              onClick={() => {
                Modal.confirm({
                  title: '删除文件',
                  content: `确定要删除文件 "${fileName}" 吗？`,
                  okText: '删除',
                  cancelText: '取消',
                  okType: 'danger',
                  onOk: () => handleDeleteFile(file.unique_filename)
                });
              }}
            />
          </Tooltip>
        </div>
      </div>
    );
  };

  const renderWorkspaceTreeNode = (node, depth = 0, path = []) => {
    const folders = Array.from(node.folders.values()).sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'));
    const files = [...node.files].sort((a, b) => getWorkspaceFileParts(a).fileName.localeCompare(getWorkspaceFileParts(b).fileName, 'zh-CN'));

    return (
      <>
        {folders.map((folder) => {
          const folderPath = [...path, folder.name];
          const folderKey = folderPath.join('/');
          const collapsed = collapsedWorkspaceFolders[folderKey];
          return (
            <div key={folderKey} className={styles.workspaceFolderGroup}>
              <button
                type="button"
                className={styles.workspaceFolderHeader}
                style={{ '--depth': depth }}
                onClick={() => toggleWorkspaceFolder(folderKey)}
              >
                <RightOutlined className={`${styles.folderChevron} ${collapsed ? '' : styles.folderChevronOpen}`} />
                <FolderOutlined />
                <Tooltip title={folderKey}>
                  <strong>{folder.name}</strong>
                </Tooltip>
                <span>{countTreeFiles(folder)} 个文件</span>
              </button>
              {!collapsed && (
                <div className={styles.workspaceFolderChildren}>
                  {renderWorkspaceTreeNode(folder, depth + 1, folderPath)}
                </div>
              )}
            </div>
          );
        })}
        {files.map((file) => renderWorkspaceFileItem(file, depth))}
      </>
    );
  };

  const renderWorkspaceFileTree = () => {
    const tree = buildWorkspaceFileTree(uploadedFiles);
    return (
      <div className={styles.workspaceFileTree}>
        {renderWorkspaceTreeNode(tree)}
      </div>
    );
  };

  const handleDownloadFile = async (file) => {
    try {
      const blob = await downloadSessionFile(currentSession.session_id, file.unique_filename);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = file.filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
      message.success('文件下载成功');
    } catch (error) {
      message.error('文件下载失败');
    }
  };

  const handleDeleteFile = async (uniqueFilename) => {
    try {
      await deleteSessionFile(currentSession.session_id, uniqueFilename);
      setUploadedFiles(uploadedFiles.filter(f => f.unique_filename !== uniqueFilename));
      message.success('文件删除成功');
    } catch (error) {
      message.error('文件删除失败');
    }
  };

  // 图片上传（用于Vision多模态）
  const handleImageUpload = async ({ file }) => {
    // 检查文件类型
    const isImage = file.type.startsWith('image/');
    if (!isImage) {
      message.error('只能上传图片文件！');
      return;
    }

    // 检查文件大小（限制10MB）
    const isLt10M = file.size / 1024 / 1024 < 10;
    if (!isLt10M) {
      message.error('图片大小不能超过 10MB！');
      return;
    }

    // 读取文件并转换为base64
    const reader = new FileReader();
    reader.onload = (e) => {
      const base64Data = e.target.result;
      const imageData = {
        name: file.name,
        type: file.type,
        data: base64Data,
        preview: base64Data,
      };
      setVisionImages([...visionImages, imageData]);
      message.success(`图片 "${file.name}" 已添加`);
    };
    reader.onerror = () => {
      message.error('读取图片失败');
    };
    reader.readAsDataURL(file);
  };

  const handleRemoveImage = (index) => {
    setVisionImages(visionImages.filter((_, i) => i !== index));
    message.success('图片已移除');
  };

  // 提交工具调用手动确认（manual 模式）
  const handleToolConfirmation = async (confirmationId, confirmed) => {
    setSubmittingConfirmation(confirmationId);
    try {
      await submitToolConfirmation(confirmationId, confirmed);
      // 立即将 UI 状态改为"已提交"，SSE 后续事件会驱动最终状态
      setMessages(prevMessages => {
        const newMessages = [...prevMessages];
        const lastIdx = newMessages.length - 1;
        const lastMsg = { ...newMessages[lastIdx] };
        newMessages[lastIdx] = lastMsg;
        lastMsg.tool_calls = (lastMsg.tool_calls || []).map(t =>
          t.confirmation_id === confirmationId
            ? { ...t, status: confirmed ? 'running' : 'rejected' }
            : t
        );
        return newMessages;
      });
    } catch (error) {
      message.error('提交确认失败，请重试');
    } finally {
      setSubmittingConfirmation(null);
    }
  };

  // 清理工具调用结果，去掉内部字段，只显示有意义的信息
  const cleanToolResult = (result) => {
    if (!result || typeof result !== 'object') return result;
    const meta = result.execution_metadata || {};
    const cleaned = {};
    if (meta.status) cleaned['状态'] = meta.status === 'success' ? '成功' : meta.status === 'error' ? '失败' : meta.status;
    if (result.output_data) cleaned['输出'] = result.output_data;
    if (meta.execution_time) cleaned['耗时'] = `${meta.execution_time.toFixed(2)}s`;
    if (meta.stderr) cleaned['错误'] = meta.stderr;
    return Object.keys(cleaned).length > 0 ? cleaned : result;
  };

  function getToolDisplayName(tool, fallback = '工具') {
    return tool?.tool_name || tool?.name || tool?.function_name || fallback;
  }

  function getPreviewText(value, maxLength = 180) {
    if (value === null || value === undefined) return '';
    const raw = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
    const compact = String(raw).replace(/\s+/g, ' ').trim();
    return compact.length > maxLength ? `${compact.slice(0, maxLength)}...` : compact;
  }

  function getToolArgumentSummary(tool) {
    const args = tool?.arguments || tool?.parameters || {};
    const preferredKeys = ['query', 'url', 'filename', 'file_name', 'path', 'input', 'keyword'];
    for (const key of preferredKeys) {
      if (args[key]) {
        return `${key}: ${getPreviewText(args[key], 72)}`;
      }
    }
    const keys = Object.keys(args || {});
    if (!keys.length) return '无参数';
    return keys.slice(0, 3).map((key) => `${key}: ${getPreviewText(args[key], 40)}`).join(' · ');
  }

  function getToolResultSummary(tool) {
    if (tool?.error) return getPreviewText(tool.error, 120);
    const result = cleanToolResult(tool?.result);
    if (!result) return '';
    if (typeof result === 'string') return getPreviewText(result, 140);
    if (result.answer) return getPreviewText(result.answer, 140);
    if (result.preview) return getPreviewText(result.preview, 140);
    if (result.content) return getPreviewText(result.content, 140);
    if (Array.isArray(result.results) && result.results.length > 0) {
      return `返回 ${result.results.length} 条结果，首条：${getPreviewText(result.results[0]?.title || result.results[0], 90)}`;
    }
    return getPreviewText(result, 140);
  }

  function renderToolResultPreview(tool) {
    const result = cleanToolResult(tool?.result);
    if (!result || typeof result !== 'object') return null;
    const searchResults = Array.isArray(result.results) ? result.results.filter(item => item?.url) : [];
    if (!searchResults.length && !result.answer) return null;

    return (
      <div style={{ marginTop: 10, display: 'grid', gap: 10 }}>
        {result.answer && (
          <div style={{
            padding: '10px 12px',
            borderRadius: 8,
            background: '#f8fafc',
            border: '1px solid #e6ebf1',
            color: '#334155',
            lineHeight: 1.7,
          }}>
            {getPreviewText(result.answer, 360)}
          </div>
        )}
        {searchResults.slice(0, 6).map((item, index) => (
          <div
            key={`${item.url}-${index}`}
            style={{
              padding: '10px 12px',
              borderRadius: 8,
              background: '#ffffff',
              border: '1px solid #e6ebf1',
            }}
          >
            <a
              href={item.url}
              target="_blank"
              rel="noopener noreferrer"
              style={{ color: '#1f4f82', fontWeight: 600 }}
            >
              {item.title || item.url}
            </a>
            <div style={{ marginTop: 4, color: '#64748b', fontSize: 12, wordBreak: 'break-all' }}>
              {item.url}
            </div>
            {item.content && (
              <div style={{ marginTop: 6, color: '#475569', fontSize: 13, lineHeight: 1.7 }}>
                {getPreviewText(item.content, 220)}
              </div>
            )}
          </div>
        ))}
      </div>
    );
  }

  function renderLinkedJson(value, preProps = {}, prefix = '') {
    const jsonText = `${prefix}${JSON.stringify(value, null, 2)}`;
    const parts = jsonText.split(/(https?:\/\/[^\s"\\]+)/g);

    return (
      <pre {...preProps}>
        {parts.map((part, index) => {
          if (/^https?:\/\//.test(part)) {
            return (
              <a
                key={`${part}-${index}`}
                href={part}
                target="_blank"
                rel="noopener noreferrer"
                style={{ color: '#1f4f82', textDecoration: 'underline', textUnderlineOffset: 2 }}
              >
                {part}
              </a>
            );
          }
          return part;
        })}
      </pre>
    );
  }

  function buildToolStepDescription(tools = []) {
    if (!tools.length) return '继续推理';
    const names = [...new Set(tools.map((tool) => getToolDisplayName(tool)).filter(Boolean))];
    const prefix = `调用 ${tools.length} 个工具：${names.slice(0, 3).join('、')}${names.length > 3 ? ' 等' : ''}`;
    const outputs = tools.map(getToolResultSummary).filter(Boolean);
    return outputs.length ? `${prefix}。${outputs[0]}` : `${prefix}，正在整理结果`;
  }

  function getToolNameTags(names = []) {
    const counts = names.reduce((acc, name) => {
      if (!name) return acc;
      acc[name] = (acc[name] || 0) + 1;
      return acc;
    }, {});
    return Object.entries(counts).map(([name, count]) => ({
      name,
      label: count > 1 ? `${name} x${count}` : name,
    }));
  }

  const renderMessage = (msg, index) => {
    const isUser = msg.role === 'user';
    const userName = getCurrentUser().displayName || getCurrentUser().username || '用户';
    const agentName = agent?.display_name || '智能体';
    const getStatusColor = (status) => {
      if (status === 'completed') return 'success';
      if (status === 'failed' || status === 'rejected') return 'error';
      if (status === 'pending_confirmation') return 'warning';
      return 'processing';
    };
    const getStepLinkedTools = (step) => {
      const tools = msg.tool_calls || [];
      const ids = step?.tool_call_ids || [];
      if (ids.length) {
        return tools.filter((tool) => ids.includes(tool.tool_call_id));
      }
      if (step?.step_id) {
        const byStep = tools.filter((tool) => tool.step_id === step.step_id);
        if (byStep.length) return byStep;
      }
      return [];
    };
    const getStatusLabel = (status) => {
      if (status === 'completed') return '已完成';
      if (status === 'failed') return '失败';
      if (status === 'rejected') return '已拒绝';
      if (status === 'pending_confirmation') return '待确认';
      return '执行中';
    };

    return (
      <div
        key={index}
        className={isUser ? styles.userMessage : styles.assistantMessage}
      >
        <div className={styles.messageAvatar}>
          {isUser ? <UserOutlined /> : <RobotOutlined />}
        </div>
        <div className={styles.messageContent}>
          <div className={styles.messageHeader}>
            <Text strong>{isUser ? userName : agentName}</Text>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {formatBeijingTime(msg.timestamp)}
            </Text>
          </div>
          <div className={`${styles.messageText} ${msg.executing && msg.content ? styles.streamingMessageText : ''}`}>
            {msg.content ? (
              isUser ? (
                // 用户消息可能是文本或多模态
                typeof msg.content === 'string' ? msg.content : (
                  msg.content.find(c => c.type === 'text')?.text || ''
                )
              ) : (
                <>
                  <ReactMarkdown components={markdownComponents}>{msg.content}</ReactMarkdown>
                  {msg.executing && <span className={styles.streamCursor} />}
                </>
              )
            ) : msg.executing ? (
              <Space className={styles.thinkingState}>
                <Spin size="small" />
                <Text type="secondary">正在生成回复...</Text>
              </Space>
            ) : !msg.attachments ? (
              <Text type="secondary">正在思考...</Text>
            ) : null}
          </div>

          {/* Vision图片 */}
          {msg.visionImages && msg.visionImages.length > 0 && (
            <div className={styles.visionGrid}>
              {msg.visionImages.map((img, idx) => (
                <img
                  key={idx}
                  src={img.preview}
                  alt={img.name}
                />
              ))}
            </div>
          )}

          {/* 文件附件 */}
          {msg.attachments && msg.attachments.length > 0 && (
            <div className={styles.attachments}>
              {msg.attachments.map((file, idx) => (
                <div key={idx} className={styles.attachmentChip}>
                  <PaperClipOutlined />
                  <Text style={{ fontSize: 14 }}>{file.filename}</Text>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    ({(file.file_size / 1024).toFixed(1)} KB)
                  </Text>
                </div>
              ))}
            </div>
          )}

          {/* 工具调用手动确认提示（manual 模式，待用户决策时显示） */}
          {msg.tool_calls && msg.tool_calls
            .filter(t => t.status === 'pending_confirmation')
            .map(tool => (
              <Alert
                key={tool.confirmation_id}
                type="warning"
                showIcon
                icon={<QuestionCircleOutlined />}
                style={{ marginTop: 12 }}
                message={
                  <Space>
                    <Text strong>智能体请求调用工具：</Text>
                    <Text code>{tool.tool_name}</Text>
                  </Space>
                }
                description={
                  <div>
                    <pre style={{
                      fontSize: 12, margin: '8px 0 12px',
                      background: '#fffbe6', padding: 8, borderRadius: 4,
                      whiteSpace: 'pre-wrap', wordBreak: 'break-all',
                    }}>
                      {JSON.stringify(tool.arguments, null, 2)}
                    </pre>
                    <Space>
                      <Button
                        type="primary"
                        size="small"
                        icon={<CheckOutlined />}
                        loading={submittingConfirmation === tool.confirmation_id}
                        onClick={() => handleToolConfirmation(tool.confirmation_id, true)}
                      >
                        确认执行
                      </Button>
                      <Button
                        danger
                        size="small"
                        icon={<CloseOutlined />}
                        loading={submittingConfirmation === tool.confirmation_id}
                        onClick={() => handleToolConfirmation(tool.confirmation_id, false)}
                      >
                        拒绝
                      </Button>
                    </Space>
                  </div>
                }
              />
            ))
          }

          {/* 工具调用 */}
          {msg.tool_calls && msg.tool_calls.length > 0 && (
            <div className={styles.toolCalls}>
              <Collapse ghost>
                <Panel
                  header={
                    <Space>
                      <ToolOutlined />
                      <Text>工具调用 ({msg.tool_calls.length})</Text>
                    </Space>
                  }
                  key="1"
                >
                  <Collapse ghost className={styles.detailCollapse}>
                    {msg.tool_calls.map((tool, idx) => (
                      <Panel
                        key={idx}
                        header={
                          <div className={styles.detailHeader}>
                            <span>{tool.tool_name || tool.name || `工具 ${idx + 1}`}</span>
                            <Tag color={getStatusColor(tool.status)}>{getStatusLabel(tool.status)}</Tag>
                          </div>
                        }
                      >
                        <div style={{ marginBottom: 10 }}>
                          <Text type="secondary">调用摘要</Text>
                          <div style={{ marginTop: 4, color: '#253348' }}>
                            {getToolArgumentSummary(tool)}
                          </div>
                        </div>
                        {renderLinkedJson(tool.arguments, { style: { marginTop: 8, fontSize: 12 } }, '参数: ')}
                        {(tool.result || tool.error) && (
                          <div style={{ marginTop: 8 }}>
                            <Text type="secondary">输出摘要</Text>
                            <div style={{
                              marginTop: 4,
                              padding: '10px 12px',
                              borderRadius: 8,
                              background: '#f6f8fa',
                              border: '1px solid #e6ebf1',
                              color: tool.error ? '#b42318' : '#445164',
                              fontSize: 13,
                              lineHeight: 1.7,
                              whiteSpace: 'pre-wrap',
                              wordBreak: 'break-word',
                            }}>
                              {getToolResultSummary(tool) || '暂无输出摘要'}
                            </div>
                          </div>
                        )}
                        {tool.result && (
                          <div style={{ marginTop: 8 }}>
                            <Text type="secondary">结果详情：</Text>
                            {renderToolResultPreview(tool)}
                            {renderLinkedJson(cleanToolResult(tool.result), { style: { fontSize: 12 } })}
                          </div>
                        )}
                        {tool.error && (
                          <div style={{ marginTop: 8 }}>
                            <Text type="danger">错误：{tool.error}</Text>
                          </div>
                        )}
                      </Panel>
                    ))}
                  </Collapse>
                </Panel>
              </Collapse>
            </div>
          )}

          {/* 执行计划（Plan-and-Execute 模式） */}
          {msg.planContent && (
            <div className={styles.steps} style={{ marginTop: 8 }}>
              <Collapse ghost>
                <Panel
                  header={
                    <Space>
                      <FileTextOutlined />
                      <Text>执行计划</Text>
                    </Space>
                  }
                  key="plan"
                >
                  <ReactMarkdown components={markdownComponents}>{msg.planContent}</ReactMarkdown>
                </Panel>
              </Collapse>
            </div>
          )}

          {/* 子任务执行过程（Plan-and-Execute 模式） */}
          {msg.subtaskContents && msg.subtaskContents.length > 0 && (
            <div className={styles.steps} style={{ marginTop: 8 }}>
              <Collapse ghost>
                <Panel
                  header={
                    <Space>
                      <ThunderboltOutlined />
                      <Text>执行过程 ({msg.subtaskContents.length} 个子任务)</Text>
                    </Space>
                  }
                  key="subtasks"
                >
                  {msg.subtaskContents.map((subtaskContent, idx) => (
                    <div key={idx} style={{ marginBottom: idx < msg.subtaskContents.length - 1 ? 16 : 0 }}>
                      <ReactMarkdown components={markdownComponents}>{subtaskContent}</ReactMarkdown>
                      {idx < msg.subtaskContents.length - 1 && <Divider style={{ margin: '8px 0' }} />}
                    </div>
                  ))}
                </Panel>
              </Collapse>
            </div>
          )}

          {/* 执行步骤 */}
          {msg.steps && msg.steps.length > 0 && (
            <div className={styles.steps}>
              <Collapse ghost>
                <Panel
                  header={
                    <Space>
                      <ClockCircleOutlined />
                      <Text>执行步骤 ({msg.steps.length})</Text>
                    </Space>
                  }
                  key="1"
                >
                  <Collapse ghost className={styles.detailCollapse}>
                    {msg.steps.map((step, idx) => (
                      <Panel
                        key={idx}
                        header={
                          <div className={styles.detailHeader}>
                            <span>{step.name || `步骤 ${idx + 1}`}</span>
                            <Tag color={step.status === 'completed' ? 'success' : step.status === 'failed' ? 'error' : 'processing'}>
                              {step.status === 'completed' ? '已完成' : step.status === 'failed' ? '失败' : '执行中'}
                            </Tag>
                          </div>
                        }
                      >
                        <div style={{ display: 'grid', gap: 10 }}>
                          {step.description ? (
                            <div style={{ marginTop: 4 }}>
                              <Text type="secondary">{step.description}</Text>
                            </div>
                          ) : (
                            <Text type="secondary">暂无详细说明</Text>
                          )}
                          {(step.streamContent || step.llmContent) && (
                            <div className={styles.stepStreamOutput}>
                              <div className={styles.stepStreamHeader}>
                                <ThunderboltOutlined />
                                <span>{step.status === 'running' ? '模型正在输出' : '模型输出'}</span>
                              </div>
                              <ReactMarkdown components={markdownComponents}>{step.streamContent || step.llmContent}</ReactMarkdown>
                              {step.status === 'running' && <span className={styles.streamCursor} />}
                            </div>
                          )}
                          {step.tool_names && step.tool_names.length > 0 && (
                            <div>
                              <Text type="secondary">涉及工具</Text>
                              <div style={{ marginTop: 6, display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                                {getToolNameTags(step.tool_names).map((toolTag) => (
                                  <Tag key={`${step.step_id}-${toolTag.name}`} color="default">
                                    {toolTag.label}
                                  </Tag>
                                ))}
                              </div>
                            </div>
                          )}
                          {getStepLinkedTools(step).length > 0 && (
                            <div>
                              <Text type="secondary">步骤输出</Text>
                              <div style={{ marginTop: 8, display: 'grid', gap: 8 }}>
                                {getStepLinkedTools(step).map((tool, toolIndex) => (
                                  <div
                                    key={`${step.step_id}-${toolIndex}`}
                                    style={{
                                      padding: '10px 12px',
                                      borderRadius: 8,
                                      background: '#f6f8fa',
                                      border: '1px solid #e6ebf1',
                                    }}
                                  >
                                    <div style={{ marginBottom: 4, color: '#253348', fontWeight: 600 }}>
                                      {getToolDisplayName(tool)}
                                    </div>
                                    <div style={{ color: '#667085', fontSize: 13, lineHeight: 1.7 }}>
                                      {getToolResultSummary(tool) || '暂无输出'}
                                    </div>
                                    {renderToolResultPreview(tool)}
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}
                        </div>
                      </Panel>
                    ))}
                  </Collapse>
                </Panel>
              </Collapse>
            </div>
          )}
        </div>
      </div>
    );
  };

  if (loading) {
    return (
      <div className={styles.loading}>
        <Spin size="large" tip="加载中...">
          <div style={{ minHeight: 200 }} />
        </Spin>
      </div>
    );
  }

  const configured = isAgentConfigured();
  const canUseWorkspace = agent?.tool_config?.enable_builtin_tools;
  const canUseWebSearch = agent?.tool_config?.web_search?.enabled;
  const supportsVision = llmConfig?.supports_vision;
  const currentSessionLabel = currentSession?.name || (currentSession?.session_id ? `会话 ${currentSession.session_id.substring(0, 8)}` : '未开始会话');
  const fileMentionOptions = getFileMentionOptions();

  return (
    <div className={styles.agentDebug}>
      <div className={styles.pageHeader}>
        <div className={styles.headerLeft}>
          <div className={styles.headerInfo}>
            <Title level={3} className={styles.headerTitle}>
              {agent?.display_name || 'AI Agent'}
            </Title>
            <Text type="secondary" className={styles.headerSubtitle}>
              智能体调试工作台 · 对话、文件与工具执行过程统一查看
            </Text>
          </div>
        </div>
        <Space className={styles.headerActions}>
          <Button icon={<SettingOutlined />} onClick={openSettingsModal}>
            设置
          </Button>
          {currentSession && (
            <Button
              icon={<PlusOutlined />}
              onClick={() => {
                setCurrentSession(null);
                setMessages([]);
                setUploadedFiles([]);
              }}
              disabled={!isAgentConfigured()}
            >
              新建会话
            </Button>
          )}
        </Space>
      </div>

      {/* 配置提醒 */}
      {!isAgentConfigured() && (
        <Alert
          className={styles.configAlert}
          message="智能体未完成配置"
          description="该智能体尚未配置 LLM 和 Prompt，无法进行测试。"
          type="warning"
          showIcon
        />
      )}

      <Layout className={styles.mainLayout}>
        <aside className={styles.sidePanel}>
          <div className={styles.agentCard}>
            <div className={styles.agentAvatar}>
              <RobotOutlined />
            </div>
            <div className={styles.agentMeta}>
              <strong>{agent?.display_name || 'AI Agent'}</strong>
              <span>{agent?.name || agent?.agent_name || 'Micro Agent'}</span>
            </div>
          </div>

          <div className={styles.sideSection}>
            <div className={styles.sideSectionHeader}>
              <span>当前会话</span>
              <Tag color={currentSession ? 'processing' : 'default'}>
                {currentSession ? '进行中' : '未开始'}
              </Tag>
            </div>
            <div className={styles.sessionCard}>
              <MessageOutlined />
              <div>
                <strong>{currentSessionLabel}</strong>
                <span>{messages.length} 条消息 · {uploadedFiles.length} 个文件</span>
              </div>
            </div>
          </div>

          <div className={styles.sideSection}>
            <div className={styles.sideSectionHeader}>
              <span>能力状态</span>
            </div>
            <div className={styles.capabilityList}>
              <div>
                <ApiOutlined />
                <span>模型与提示词</span>
                <Tag color={configured ? 'success' : 'warning'}>{configured ? '已配置' : '待配置'}</Tag>
              </div>
              <div>
                <FileTextOutlined />
                <span>工作空间文件</span>
                <Tag color={canUseWorkspace ? 'processing' : 'default'}>{canUseWorkspace ? '可用' : '未启用'}</Tag>
              </div>
              <div>
                <ToolOutlined />
                <span>联网搜索</span>
                <Tag color={canUseWebSearch ? 'processing' : 'default'}>{canUseWebSearch ? '开启' : '关闭'}</Tag>
              </div>
              <div>
                <PictureOutlined />
                <span>图片输入</span>
                <Tag color={supportsVision ? 'processing' : 'default'}>{supportsVision ? '支持' : '不支持'}</Tag>
              </div>
            </div>
          </div>

          <div className={styles.sideSection}>
            <div className={styles.sideSectionHeader}>
              <span>快捷输入</span>
            </div>
            <div className={styles.promptHints}>
              {['总结当前工作空间文件', '列出你的可用工具', '给我一个分步骤执行计划'].map((text) => (
                <button key={text} type="button" onClick={() => setInput(text)}>
                  {text}
                </button>
              ))}
            </div>
          </div>
        </aside>

        <Content className={styles.content}>
          <div className={styles.workspaceHeader}>
            <Tabs activeKey={activeTab} onChange={setActiveTab} className={styles.tabs}>
              <TabPane tab={<span><MessageOutlined />聊天测试</span>} key="chat" />
              <TabPane tab={<span><ClockCircleOutlined />会话历史</span>} key="history" />
              {canUseWorkspace && <TabPane tab={<span><FileTextOutlined />工作空间文件</span>} key="workspace" />}
            </Tabs>
          </div>

          <div className={styles.tabBody}>
            {activeTab === 'chat' && (
              <div className={styles.chatContainer}>
                <div className={styles.messageList}>
                  {messages.length === 0 ? (
                    <div className={styles.emptyChat}>
                      <div className={styles.emptyIcon}>
                        <RobotOutlined />
                      </div>
                      <h2>开始调试智能体</h2>
                      <p>输入任务、上传文件或图片，观察回复、工具调用与执行步骤。</p>
                      <div className={styles.emptyPrompts}>
                        {debugPrompts.map((item, index) => (
                          <button key={`${item.label}-${index}`} type="button" onClick={() => setInput(item.prompt)}>
                            {item.label}
                          </button>
                        ))}
                      </div>
                    </div>
                  ) : (
                    messages.map((msg, index) => renderMessage(msg, index))
                  )}
                  <div ref={messagesEndRef} />
                </div>

                <div className={styles.inputArea}>
                  {visionImages.length > 0 && (
                    <div className={styles.previewStrip}>
                      <Text type="secondary" className={styles.previewTitle}>
                        待发送图片 ({visionImages.length})
                      </Text>
                      <Space wrap>
                        {visionImages.map((img, idx) => (
                          <div key={idx} className={styles.imagePreview}>
                            <img
                              src={img.preview}
                              alt={img.name}
                            />
                            <Button
                              type="text"
                              danger
                              size="small"
                              icon={<DeleteOutlined />}
                              onClick={() => handleRemoveImage(idx)}
                              title="移除图片"
                            />
                          </div>
                        ))}
                      </Space>
                    </div>
                  )}

                  <div className={styles.inputBox}>
                    {canUseWorkspace && fileMention.open && (
                      <div className={styles.fileMentionPanel}>
                        <div className={styles.fileMentionHeader}>
                          <span><FileTextOutlined /> 输入 / 搜索工作空间文件</span>
                          <em>{fileMentionOptions.length} 项</em>
                        </div>
                        {fileMentionOptions.length === 0 ? (
                          <div className={styles.fileMentionEmpty}>没有匹配的文件</div>
                        ) : (
                          <div className={styles.fileMentionList}>
                            {fileMentionOptions.map((file, index) => {
                              const { fileName, folders, fullPath } = getWorkspaceFileParts(file);
                              return (
                                <button
                                  type="button"
                                  key={file.unique_filename || fullPath}
                                  className={`${styles.fileMentionItem} ${index === fileMentionActiveIndex ? styles.fileMentionItemActive : ''}`}
                                  onMouseDown={(event) => {
                                    event.preventDefault();
                                    insertFileMention(file, true);
                                  }}
                                >
                                  <FileTextOutlined />
                                  <span>
                                    <strong>{fileName}</strong>
                                    <small>{folders.length > 0 ? folders.join(' / ') : '当前工作空间'}</small>
                                  </span>
                                </button>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    )}

                    {canUseWorkspace && (
                      <Upload
                        customRequest={handleFileUpload}
                        showUploadList={false}
                        disabled={!isAgentConfigured()}
                      >
                        <Tooltip title="上传文件">
                          <Button
                            className={styles.iconAction}
                            icon={<PaperClipOutlined />}
                            disabled={!configured}
                          />
                        </Tooltip>
                      </Upload>
                    )}

                    {supportsVision && (
                      <Upload
                        customRequest={handleImageUpload}
                        showUploadList={false}
                        accept="image/*"
                        disabled={!isAgentConfigured()}
                      >
                        <Tooltip title="上传图片（Vision）">
                          <Button
                            className={styles.iconAction}
                            icon={<PictureOutlined />}
                            disabled={!configured}
                          />
                        </Tooltip>
                      </Upload>
                    )}

                    <TextArea
                      ref={inputRef}
                      value={input}
                      onChange={handleInputChange}
                      onKeyDown={handleInputKeyDown}
                      onClick={handleInputCursorActivity}
                      onSelect={handleInputCursorActivity}
                      onPressEnter={(e) => {
                        if (fileMention.open) {
                          e.preventDefault();
                          return;
                        }
                        if (!e.shiftKey) {
                          e.preventDefault();
                          handleSendMessage();
                        }
                      }}
                      placeholder={isAgentConfigured() ? "输入消息... (Shift+Enter 换行)" : "请先配置 LLM 和 Prompt"}
                      autoSize={{ minRows: 1, maxRows: 4 }}
                      disabled={sending || !configured}
                    />

                    <Button
                      type="primary"
                      className={styles.sendButton}
                      icon={<SendOutlined />}
                      onClick={handleSendMessage}
                      loading={sending}
                      disabled={!configured}
                    />
                  </div>
                  <div className={styles.inputMeta}>
                    <span>Enter 发送，Shift + Enter 换行{canUseWorkspace ? ' · / 搜索文件' : ''}</span>
                    <span>{input.length} 字</span>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'history' && (
              <div className={styles.historyContainer}>
                <div className={styles.tabPageHeader}>
                  <div>
                    <h3>会话历史</h3>
                    <p>继续历史会话或清理不再需要的调试记录。</p>
                  </div>
                  <Tag>{sessionHistory.length} 个会话</Tag>
                </div>
                {sessionHistory.length === 0 ? (
                  <Empty description="本智能体暂无会话记录" style={{ padding: '60px 0' }} />
                ) : (
                  <div className={styles.historyList}>
                    {sessionHistory.map(session => {
                      const isCurrentSession = currentSession && currentSession.session_id === session.session_id;
                      return (
                        <div
                          key={session.session_id}
                          className={`${styles.historyCard} ${isCurrentSession ? styles.currentHistoryCard : ''}`}
                        >
                          <div className={styles.historyMain}>
                            <div className={styles.historyIcon}>
                              <MessageOutlined />
                            </div>
                            <div className={styles.historyInfo}>
                              <div className={styles.historyTitle}>
                                <Text strong>{session.name || `会话 ${session.session_id.substring(0, 8)}`}</Text>
                                {isCurrentSession && <Tag color="blue">当前会话</Tag>}
                                <Tag color="default">{session.total_messages || 0} 条消息</Tag>
                              </div>
                              <div className={styles.historyMeta}>
                                <span>创建：{formatBeijingTime(session.created_at)}</span>
                                <span>活动：{formatBeijingTime(session.last_activity)}</span>
                                <span>状态：{session.status}</span>
                                {session.total_tokens ? <span>Token：{session.total_tokens}</span> : null}
                              </div>
                              <Text code className={styles.historyId}>{session.session_id}</Text>
                            </div>
                          </div>
                          <div className={styles.historyActions}>
                            <Button
                              type="primary"
                              size="small"
                              icon={<MessageOutlined />}
                              onClick={() => handleContinueSession(session)}
                              disabled={isCurrentSession}
                            >
                              继续
                            </Button>
                            <Button
                              danger
                              size="small"
                              icon={<DeleteOutlined />}
                              onClick={() => {
                                Modal.confirm({
                                  title: '删除会话',
                                  content: `确定要删除会话「${session.name || session.session_id.substring(0, 8)}」吗？此操作无法撤销。`,
                                  okText: '删除',
                                  cancelText: '取消',
                                  okType: 'danger',
                                  onOk: () => handleDeleteSession(session.session_id)
                                });
                              }}
                            >
                              删除
                            </Button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {activeTab === 'workspace' && canUseWorkspace && (
                <div className={styles.workspaceContainer}>
                  <div className={styles.tabPageHeader}>
                    <div>
                      <h3>工作空间文件</h3>
                      <p>管理当前会话可引用和下载的文件。</p>
                    </div>
                    <Button icon={<ReloadOutlined />} onClick={loadSessionFiles} disabled={!currentSession}>
                      刷新
                    </Button>
                  </div>
                  {currentSession && (
                    <div className={styles.workspaceToolbar}>
                      <div>
                        <Text strong style={{ fontSize: 16 }}>
                          会话工作空间: {currentSession.name || currentSession.session_id.substring(0, 8)}
                        </Text>
                        <Text type="secondary" style={{ marginLeft: 12, fontSize: 14 }}>
                          {uploadedFiles.length} 个文件
                        </Text>
                      </div>
                    </div>
                  )}
                  {!currentSession ? (
                    <Empty description="请先开始对话" style={{ padding: '60px 0' }} />
                  ) : uploadedFiles.length === 0 ? (
                    <Empty
                      description="工作空间暂无文件，请在聊天页面上传文件"
                      style={{ padding: '60px 0' }}
                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                    />
                  ) : (
                    renderWorkspaceFileTree()
                  )}
                </div>
            )}
          </div>
        </Content>
      </Layout>

      <Modal
        title={<Space><SettingOutlined />模型设置</Space>}
        open={settingsVisible}
        onOk={handleSettingsSubmit}
        onCancel={() => setSettingsVisible(false)}
        okText="保存"
        cancelText="取消"
        confirmLoading={settingsSaving}
        width={620}
        destroyOnClose
      >
        <Form form={settingsForm} layout="vertical">
          <Form.Item name="base_url" label="Base URL" rules={[{ required: true, message: '请输入 Base URL' }]}>
            <Input placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1" />
          </Form.Item>
          <Form.Item name="api_key" label="API Key">
            <Input.Password placeholder="sk-...（留空则不修改）" autoComplete="new-password" />
          </Form.Item>
          <Form.Item name="model" label="模型" rules={[{ required: true, message: '请输入模型名称' }]}>
            <Input placeholder="qwen3.6-plus" />
          </Form.Item>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 12 }}>
            <Form.Item name="temperature" label="Temperature" rules={[{ required: true }]}>
              <Input type="number" min={0} max={2} step={0.1} />
            </Form.Item>
            <Form.Item name="max_tokens" label="Max Tokens" rules={[{ required: true }]}>
              <Input type="number" min={1} step={1} />
            </Form.Item>
            <Form.Item name="top_p" label="Top P">
              <Input type="number" min={0} max={1} step={0.05} />
            </Form.Item>
          </div>
          <Space size="large">
            <Form.Item name="enable_thinking" valuePropName="checked" label="深度思考">
              <Switch />
            </Form.Item>
            <Form.Item name="supports_vision" valuePropName="checked" label="视觉输入">
              <Switch />
            </Form.Item>
          </Space>
        </Form>
      </Modal>

    </div>
  );
};

export default AgentDebug;
