/**
 * 时间格式化工具
 * 将UTC时间转换为北京时间（UTC+8）并格式化
 */

/**
 * 格式化UTC时间为北京时间字符串
 * @param {string|Date} utcTime - UTC时间字符串或Date对象
 * @param {boolean} showSeconds - 是否显示秒，默认true
 * @returns {string} 格式化后的北京时间字符串
 */
export const formatBeijingTime = (utcTime, showSeconds = true) => {
  if (!utcTime) return '-';

  try {
    let timeStr = utcTime;

    // 如果时间字符串没有时区标识符（Z或+/-时区），添加Z表示UTC时间
    // 否则JavaScript会把它当作本地时间解析！
    if (typeof timeStr === 'string' && !timeStr.endsWith('Z') && !timeStr.match(/[+-]\d{2}:\d{2}$/)) {
      // 移除可能的毫秒部分的多余0，然后加Z
      timeStr = timeStr.replace(/(\.\d+)?0*$/, '$1') + 'Z';
    }

    const date = new Date(timeStr);

    // 检查日期是否有效
    if (isNaN(date.getTime())) {
      return '-';
    }

    // 获取UTC时间戳，加上8小时（28800000毫秒 = 8 * 60 * 60 * 1000）
    const beijingTimestamp = date.getTime() + 8 * 60 * 60 * 1000;
    const beijingDate = new Date(beijingTimestamp);

    // 使用UTC方法获取时间部分（因为我们已经在时间戳上加了8小时）
    const year = beijingDate.getUTCFullYear();
    const month = String(beijingDate.getUTCMonth() + 1).padStart(2, '0');
    const day = String(beijingDate.getUTCDate()).padStart(2, '0');
    const hour = String(beijingDate.getUTCHours()).padStart(2, '0');
    const minute = String(beijingDate.getUTCMinutes()).padStart(2, '0');
    const second = String(beijingDate.getUTCSeconds()).padStart(2, '0');

    if (showSeconds) {
      return `${year}-${month}-${day} ${hour}:${minute}:${second}`;
    } else {
      return `${year}-${month}-${day} ${hour}:${minute}`;
    }
  } catch (error) {
    console.error('时间格式化失败:', error);
    return '-';
  }
};
