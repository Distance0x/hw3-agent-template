"""
PDF 生成工具

支持从 Markdown、Word 文档生成 PDF 文件。
依赖: reportlab (基础PDF生成), markdown2 (Markdown解析), python-docx (Word读取)

功能：
- generate_pdf_from_markdown: 从Markdown文件生成PDF
- generate_pdf_from_word: 从Word文档生成PDF
- generate_pdf_from_text: 从纯文本生成PDF
"""
from typing import List, Dict, Any, Optional
from pathlib import Path
import platform
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class PdfGeneratorTool(BaseBuiltinTool):
    """PDF 生成工具（需要 reportlab, markdown2）"""

    def __init__(self, workspace_path: str):
        super().__init__(workspace_path)
        self._font_registered = False
        self._chinese_font_name = None

    def _register_chinese_font(self):
        """注册中文字体（支持跨平台）"""
        if self._font_registered:
            return self._chinese_font_name

        try:
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.ttfonts import TTFont
            import os

            system = platform.system()
            font_paths = []

            # 根据不同操作系统查找中文字体
            if system == "Windows":
                font_paths = [
                    "C:/Windows/Fonts/msyh.ttc",      # 微软雅黑
                    "C:/Windows/Fonts/simsun.ttc",    # 宋体
                    "C:/Windows/Fonts/simhei.ttf",    # 黑体
                ]
            elif system == "Darwin":  # macOS
                font_paths = [
                    "/System/Library/Fonts/PingFang.ttc",           # 苹方
                    "/System/Library/Fonts/STHeiti Light.ttc",      # 华文黑体
                    "/Library/Fonts/Arial Unicode.ttf",
                ]
            elif system == "Linux":
                font_paths = [
                    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",  # 文泉驿微米黑
                    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
                    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
                ]

            # 尝试注册找到的第一个可用字体
            for font_path in font_paths:
                if os.path.exists(font_path):
                    try:
                        # 对于.ttc文件，需要指定字体索引
                        if font_path.endswith('.ttc'):
                            # .ttc文件包含多个字体，使用第一个
                            pdfmetrics.registerFont(TTFont('ChineseFont', font_path, subfontIndex=0))
                        else:
                            pdfmetrics.registerFont(TTFont('ChineseFont', font_path))

                        self._font_registered = True
                        self._chinese_font_name = 'ChineseFont'
                        logger.info(f"PdfGeneratorTool: 成功注册中文字体: {font_path}")
                        return self._chinese_font_name
                    except Exception as e:
                        logger.warning(f"PdfGeneratorTool: 注册字体失败 {font_path}: {e}")
                        continue

            # 如果没有找到字体，记录警告
            logger.warning("PdfGeneratorTool: 未找到系统中文字体，PDF中文可能显示为方块")
            return None

        except Exception as e:
            logger.error(f"PdfGeneratorTool: 字体注册异常: {e}")
            return None

    def _get_chinese_style(self, base_style):
        """获取支持中文的样式"""
        from reportlab.lib.styles import ParagraphStyle

        chinese_font = self._register_chinese_font()
        if chinese_font:
            return ParagraphStyle(
                name='ChineseStyle',
                parent=base_style,
                fontName=chinese_font,
                fontSize=12,
                leading=16,
            )
        return base_style

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "generate_pdf_from_markdown",
                "display_name": "从Markdown生成PDF",
                "description": "将工作空间中的Markdown文件转换为PDF文档",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "markdown_filename": {"type": "string", "description": "Markdown源文件名（.md）"},
                        "pdf_filename": {"type": "string", "description": "输出PDF文件名（.pdf）"}
                    },
                    "required": ["markdown_filename", "pdf_filename"]
                }
            },
            {
                "function_name": "generate_pdf_from_word",
                "display_name": "从Word生成PDF",
                "description": "将工作空间中的Word文档转换为PDF",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "word_filename": {"type": "string", "description": "Word源文件名（.docx）"},
                        "pdf_filename": {"type": "string", "description": "输出PDF文件名（.pdf）"}
                    },
                    "required": ["word_filename", "pdf_filename"]
                }
            },
            {
                "function_name": "generate_pdf_from_text",
                "display_name": "从文本生成PDF",
                "description": "将文本内容生成为PDF文档",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "pdf_filename": {"type": "string", "description": "输出PDF文件名（.pdf）"},
                        "content": {"type": "string", "description": "文本内容"},
                        "title": {"type": "string", "description": "文档标题（可选）"}
                    },
                    "required": ["pdf_filename", "content"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        if function_name == "generate_pdf_from_markdown":
            return self.generate_pdf_from_markdown(
                arguments["markdown_filename"],
                arguments["pdf_filename"]
            )
        elif function_name == "generate_pdf_from_word":
            return self.generate_pdf_from_word(
                arguments["word_filename"],
                arguments["pdf_filename"]
            )
        elif function_name == "generate_pdf_from_text":
            return self.generate_pdf_from_text(
                arguments["pdf_filename"],
                arguments["content"],
                arguments.get("title")
            )
        raise NotImplementedError(f"PdfGeneratorTool 不支持: {function_name}")

    def generate_pdf_from_markdown(self, markdown_filename: str, pdf_filename: str) -> Dict[str, Any]:
        """从 Markdown 生成 PDF"""
        try:
            from reportlab.lib.pagesizes import letter, A4
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import inch
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak
            from reportlab.lib.enums import TA_LEFT, TA_CENTER
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.ttfonts import TTFont
            import markdown2
        except ImportError:
            return {"success": False, "error": "需要安装 reportlab 和 markdown2: pip install reportlab markdown2"}

        try:
            # 读取 Markdown 文件
            md_path = Path(self._get_safe_path(markdown_filename))
            if not md_path.exists():
                return {"success": False, "error": f"Markdown文件不存在: {markdown_filename}"}

            with open(md_path, 'r', encoding='utf-8') as f:
                md_content = f.read()

            # 转换 Markdown 为 HTML
            html_content = markdown2.markdown(md_content)

            # 生成 PDF
            pdf_path = Path(self._get_safe_path(pdf_filename))
            doc = SimpleDocTemplate(str(pdf_path), pagesize=A4)
            story = []
            styles = getSampleStyleSheet()

            # 获取支持中文的样式
            chinese_style = self._get_chinese_style(styles['Normal'])

            # 简单的文本转换（不完美但可用）
            lines = html_content.split('\n')
            for line in lines:
                if line.strip():
                    # 去除HTML标签的简单处理
                    clean_line = line.replace('<p>', '').replace('</p>', '')
                    clean_line = clean_line.replace('<h1>', '').replace('</h1>', '')
                    clean_line = clean_line.replace('<h2>', '').replace('</h2>', '')
                    clean_line = clean_line.replace('<h3>', '').replace('</h3>', '')
                    clean_line = clean_line.replace('<strong>', '').replace('</strong>', '')
                    clean_line = clean_line.replace('<em>', '').replace('</em>', '')

                    if clean_line.strip():
                        try:
                            para = Paragraph(clean_line, chinese_style)
                            story.append(para)
                            story.append(Spacer(1, 0.2 * inch))
                        except:
                            # 如果有特殊字符导致错误，跳过
                            pass

            doc.build(story)

            logger.info(f"PdfGeneratorTool: 从 Markdown 生成 PDF: {markdown_filename} -> {pdf_filename}")
            return {
                "success": True,
                "source": markdown_filename,
                "output": pdf_filename,
                "size": pdf_path.stat().st_size
            }
        except Exception as e:
            logger.error(f"PdfGeneratorTool: 生成PDF失败: {e}")
            return {"success": False, "error": f"生成PDF失败: {str(e)}"}

    def generate_pdf_from_word(self, word_filename: str, pdf_filename: str) -> Dict[str, Any]:
        """从 Word 文档生成 PDF"""
        try:
            from docx import Document
            from reportlab.lib.pagesizes import A4
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.lib.units import inch
        except ImportError:
            return {"success": False, "error": "需要安装 python-docx 和 reportlab: pip install python-docx reportlab"}

        try:
            # 读取 Word 文件
            word_path = Path(self._get_safe_path(word_filename))
            if not word_path.exists():
                return {"success": False, "error": f"Word文件不存在: {word_filename}"}

            doc = Document(word_path)
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]

            # 生成 PDF
            pdf_path = Path(self._get_safe_path(pdf_filename))
            pdf_doc = SimpleDocTemplate(str(pdf_path), pagesize=A4)
            story = []
            styles = getSampleStyleSheet()

            # 获取支持中文的样式
            chinese_style = self._get_chinese_style(styles['Normal'])

            for para_text in paragraphs:
                try:
                    para = Paragraph(para_text, chinese_style)
                    story.append(para)
                    story.append(Spacer(1, 0.2 * inch))
                except:
                    # 跳过有问题的段落
                    pass

            pdf_doc.build(story)

            logger.info(f"PdfGeneratorTool: 从 Word 生成 PDF: {word_filename} -> {pdf_filename}")
            return {
                "success": True,
                "source": word_filename,
                "output": pdf_filename,
                "size": pdf_path.stat().st_size,
                "paragraphs": len(paragraphs)
            }
        except Exception as e:
            logger.error(f"PdfGeneratorTool: 生成PDF失败: {e}")
            return {"success": False, "error": f"生成PDF失败: {str(e)}"}

    def generate_pdf_from_text(self, pdf_filename: str, content: str, title: Optional[str] = None) -> Dict[str, Any]:
        """从文本内容生成 PDF"""
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.lib.units import inch
        except ImportError:
            return {"success": False, "error": "需要安装 reportlab: pip install reportlab"}

        try:
            pdf_path = Path(self._get_safe_path(pdf_filename))
            doc = SimpleDocTemplate(str(pdf_path), pagesize=A4)
            story = []
            styles = getSampleStyleSheet()

            # 获取支持中文的样式
            chinese_style = self._get_chinese_style(styles['Normal'])
            chinese_title_style = self._get_chinese_style(styles['Title'])

            # 添加标题
            if title:
                try:
                    title_para = Paragraph(title, chinese_title_style)
                    story.append(title_para)
                    story.append(Spacer(1, 0.5 * inch))
                except:
                    pass

            # 添加内容
            lines = content.split('\n')
            for line in lines:
                if line.strip():
                    try:
                        para = Paragraph(line, chinese_style)
                        story.append(para)
                        story.append(Spacer(1, 0.2 * inch))
                    except:
                        pass

            doc.build(story)

            logger.info(f"PdfGeneratorTool: 从文本生成 PDF: {pdf_filename}")
            return {
                "success": True,
                "output": pdf_filename,
                "size": pdf_path.stat().st_size
            }
        except Exception as e:
            logger.error(f"PdfGeneratorTool: 生成PDF失败: {e}")
            return {"success": False, "error": f"生成PDF失败: {str(e)}"}
