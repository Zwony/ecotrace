import os
import csv
import tempfile
from fpdf.fpdf import FPDF
import matplotlib.pyplot as plt

from ._logrows import run_totals
from .logger import logger
from .exceptions import ReportGenerationError

def sanitize_for_pdf(text):
    """Strips non-ASCII characters for safe PDF rendering.

    Args:
        text (str): Input string potentially containing non-ASCII characters.

    Returns:
        str: ASCII-safe string formatted for FPDF encoding restrictions.
    """
    return "".join(c for c in str(text) if ord(c) < 128)

def create_cpu_usage_chart(samples_data, core_count=1):
    """Renders a CPU usage line chart and saves it to a temporary PNG file.

    Generates a visual representation of CPU utilization normalized against the total
    available logical cores to prevent inflation on heavily multi-threaded systems.

    Args:
        samples_data (list): List of ``(timestamp, cpu_percent)`` float tuples.
        core_count (int): Number of logical processor cores for scaling reference.

    Returns:
        str or None: Absolute path to the generated PNG file, or None on failure.
    """
    if not samples_data:
        return None

    try:
        timestamps = [item[0] for item in samples_data]
        cpu_values = [min(item[1], 100.0) for item in samples_data]
        relative_times = [(t - timestamps[0]) for t in timestamps]

        fig, ax = plt.subplots(figsize=(10, 4))
        ax.plot(relative_times, cpu_values, linewidth=2, color='#2E8B57')
        ax.fill_between(relative_times, cpu_values, alpha=0.3, color='#2E8B57')
        ax.set_xlabel('Time (seconds)', fontsize=10)
        ax.set_ylabel('Normalized CPU Usage (%)', fontsize=10)
        ax.set_title('CPU Usage Over Time (Core-Normalized)', fontsize=12, fontweight='bold')
        ax.grid(True, alpha=0.3)
        ax.set_ylim(0, 110)
        plt.tight_layout()

        temp_file = tempfile.NamedTemporaryFile(suffix='.png', delete=False)
        plt.savefig(temp_file.name, dpi=150, bbox_inches='tight')
        plt.close(fig)
        return temp_file.name

    except Exception as e:
        logger.error(f"[ERROR] CPU usage chart generation failure: {e}")
        return None

def create_gpu_usage_chart(samples_data):
    """Renders a GPU utilization line chart and saves it as a temporary PNG.

    Args:
        samples_data (list): List of ``(timestamp, gpu_percent)`` float tuples.

    Returns:
        str or None: Path to PNG or None on failure.
    """
    if not samples_data:
        return None

    try:
        timestamps = [item[0] for item in samples_data]
        gpu_values = [min(item[1], 100.0) for item in samples_data]
        relative_times = [(t - timestamps[0]) for t in timestamps]

        fig, ax = plt.subplots(figsize=(10, 4))
        ax.plot(relative_times, gpu_values, linewidth=2, color='#4682B4')  # SteelBlue for GPU
        ax.fill_between(relative_times, gpu_values, alpha=0.3, color='#4682B4')
        ax.set_xlabel('Time (seconds)', fontsize=10)
        ax.set_ylabel('GPU Utilization (%)', fontsize=10)
        ax.set_title('GPU Utilization Over Time', fontsize=12, fontweight='bold')
        ax.grid(True, alpha=0.3)
        ax.set_ylim(0, 110)
        plt.tight_layout()

        temp_file = tempfile.NamedTemporaryFile(suffix='.png', delete=False)
        plt.savefig(temp_file.name, dpi=150, bbox_inches='tight')
        plt.close(fig)
        return temp_file.name

    except Exception as e:
        logger.error(f"[ERROR] GPU utilization chart generation failure: {e}")
        return None

def get_gemini_insights(api_key, cpu_info, gpu_info, history, region_code):
    """Fetches dynamic carbon-optimization insights from Google Gemini.

    Constructs a detailed prompt containing hardware specs, regional grid intensity,
    and recent execution history to generate actionable 'Green Coding' advice.

    Args:
        api_key (str): Google Gemini API key.
        cpu_info (dict): CPU hardware specs.
        gpu_info (dict): GPU hardware specs (optional).
        history (list): Recent measurements from CSV.
        region_code (str): ISO region for grid intensity context.

    Returns:
        str: AI-generated insights or an error message if the call fails.
    """
    if not api_key:
        return None

    try:
        import warnings
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=FutureWarning, module="google.generativeai")
            import google.generativeai as genai
        configure_fn = getattr(genai, "configure", None)
        model_cls = getattr(genai, "GenerativeModel", None)
        if not configure_fn or not model_cls:
            return None
        configure_fn(api_key=api_key)
        model = model_cls('gemini-1.5-flash')

        # Limit history to last 5 entries for prompt efficiency
        recent_history = history[-5:]
        history_summary = ""
        for row in recent_history:
            history_summary += f"- {row[1]}: {row[2]}s, {row[3]}gCO2, {row[5]}% CPU\n"

        gpu_desc = f"GPU: {gpu_info.get('brand')} ({gpu_info.get('tdp')}W)" if gpu_info else "No GPU"

        prompt = f"""
        You are 'EcoTrace AI', a green computing expert. Analyze this Python execution data and provide 3-4 concise, 
        highly technical 'Eco-Insights' for the developer to reduce their carbon footprint.
        
        SYSTEM INFO:
        - CPU: {cpu_info.get('brand')} ({cpu_info.get('cores')} cores, {cpu_info.get('tdp')}W TDP)
        - {gpu_desc}
        - Region: {region_code}
        
        RECENT PERFORMANCE HISTORY:
        {history_summary}
        
        REQUIREMENTS:
        - Focus on energy efficiency and carbon reduction.
        - Be specific to the hardware if relevant.
        - Suggest Pythonic optimizations (e.g., vectorized operations, async, library swaps).
        - Keep insights under 60 words each.
        - Response should be in the same language as the function names if possible, but default to English if unsure.
        """

        response = model.generate_content(prompt)
        return response.text.strip()

    except Exception as e:
        return f"Gemini Insights unavailable: {str(e)}"

def _load_history(log_file, run_id=None, all_runs=False):
    """Reads report rows from the audit log, limited to one run by default.

    Returns:
        tuple: ``(rows, run_ids)`` where rows are positional CSV rows with at
        least six columns and run_ids holds each row's RunID ('' if none).
    """
    if not os.path.exists(log_file):
        return [], []
    with open(log_file, mode='r', encoding='utf-8') as f:
        reader = csv.reader(f)
        header = next(reader, [])
        rows = [row for row in reader if len(row) >= 6]

    if "RunID" not in header:
        return rows, [""] * len(rows)

    idx = header.index("RunID")
    run_ids = [row[idx].strip() if idx < len(row) else "" for row in rows]
    if all_runs:
        return rows, run_ids

    target = run_id if run_id and run_id in run_ids else next(
        (rid for rid in reversed(run_ids) if rid), "")
    if not target:
        return rows, run_ids
    selected = [(row, rid) for row, rid in zip(rows, run_ids) if rid == target]
    return [r for r, _ in selected], [rid for _, rid in selected]


def generate_pdf_report(
    filename="ecotrace_full_report.pdf", 
    cpu_info=None, 
    gpu_info=None, 
    region_code="TR", 
    comparison=None, 
    cpu_samples=None,
    gpu_samples=None,
    api_key=None,
    log_file="ecotrace_log.csv",
    run_id=None,
    all_runs=False,
):
    """Builds the PDF audit report.

    By default the function history covers one run only: ``run_id`` if it
    occurs in the log, otherwise the latest run. Pass ``all_runs=True`` to
    include every run in ``log_file``.
    """
    if cpu_info is None:
        cpu_info = {"brand": "Unknown", "cores": 1, "tdp": 65.0}
        
    try:
        history, history_run_ids = _load_history(log_file, run_id, all_runs)

        pdf = FPDF()
        pdf.add_page()

        pdf.set_font("helvetica", 'B', 20)
        pdf.set_text_color(46, 139, 87)
        pdf.cell(200, 15, "EcoTrace Analysis Report", ln=True, align='C')
        pdf.ln()

        pdf.set_fill_color(245, 245, 245)
        pdf.set_font("helvetica", 'B', 12)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(0, 10, " System Information", ln=True, fill=True)
        pdf.set_font("helvetica", size=10)
        cpu_display = sanitize_for_pdf(cpu_info.get('brand', 'Unknown'))
        pdf.cell(100, 8, f"CPU: {cpu_display}", ln=False)
        pdf.cell(100, 8, f"Cores: {cpu_info.get('cores', 1)}", ln=True)
        pdf.cell(100, 8, f"TDP: {cpu_info.get('tdp', 65.0)}W", ln=False)
        pdf.cell(100, 8, f"Region: {region_code}", ln=True)
        if gpu_info:
            gpu_display = sanitize_for_pdf(gpu_info.get('brand', 'Unknown'))
            pdf.cell(100, 8, f"GPU: {gpu_display}", ln=False)
            pdf.cell(100, 8, f"GPU TDP: {gpu_info.get('tdp', 0)}W", ln=True)
        pdf.ln()

        pdf.set_font("helvetica", 'B', 12)
        pdf.cell(0, 10, " Function History", ln=True, fill=True)
        pdf.ln()
        pdf.set_font("helvetica", 'B', 9)
        pdf.set_fill_color(200, 220, 200)
        pdf.cell(40, 10, "Date", border=1, fill=True)
        pdf.cell(50, 10, "Function", border=1, fill=True)
        pdf.cell(25, 10, "Duration(s)", border=1, fill=True)
        pdf.cell(45, 10, "Carbon(gCO2)", border=1, fill=True)
        pdf.cell(30, 10, "Region", border=1, fill=True, ln=True)

        pdf.set_font("helvetica", size=8)
        total_sum, _, _ = run_totals([
            {"Function": row[1], "Duration(s)": row[2], "Carbon(gCO2)": row[3], "RunID": rid}
            for row, rid in zip(history, history_run_ids)
        ])
        for row in history:
            safe_func_name = sanitize_for_pdf(row[1])
            pdf.cell(40, 8, str(row[0]), border=1)
            pdf.cell(50, 8, safe_func_name, border=1)
            pdf.cell(25, 8, str(row[2]), border=1)
            pdf.cell(45, 8, str(row[3]), border=1)
            pdf.cell(30, 8, str(row[4]), border=1, ln=True)

        if cpu_samples:
            try:
                core_count = int(cpu_info.get("cores", 1)) if isinstance(cpu_info, dict) and cpu_info.get("cores") else 1
                if core_count <= 0:
                    core_count = 1
            except (ValueError, TypeError):
                core_count = 1
            normalized_samples = [(item[0], min(float(item[1]) / float(core_count), 100.0)) for item in cpu_samples]
            chart_path = create_cpu_usage_chart(normalized_samples, core_count)
            if chart_path:
                pdf.add_page()
                pdf.set_font("helvetica", 'B', 12)
                pdf.cell(0, 10, " CPU Usage Over Time (Core-Normalized)", ln=True, fill=True)
                pdf.ln()
                # Let the image flow from the cursor so the text below it
                # starts after the image instead of on top of it.
                pdf.image(chart_path, x=10, w=190)
                pdf.ln(2)

                normalized_values = [item[1] for item in normalized_samples]
                avg_cpu = sum(normalized_values) / len(normalized_values) if normalized_values else 0.0
                max_cpu = max(normalized_values) if normalized_values else 0.0
                min_cpu = min(normalized_values) if normalized_values else 0.0

                pdf.set_font("helvetica", size=9)
                pdf.cell(0, 8, f"Average CPU: {avg_cpu:.1f}% | Peak: {max_cpu:.1f}% | Min: {min_cpu:.1f}%", ln=True)
                if os.path.exists(chart_path): os.unlink(chart_path)

        # GPU Chart Section
        if gpu_samples:
            gpu_chart_path = create_gpu_usage_chart(gpu_samples)
            if gpu_chart_path:
                pdf.add_page()
                pdf.set_font("helvetica", 'B', 12)
                pdf.cell(0, 10, " GPU Utilization Over Time", ln=True, fill=True)
                pdf.ln()
                pdf.image(gpu_chart_path, x=10, w=190)
                pdf.ln(2)

                gpu_values = [item[1] for item in gpu_samples]
                avg_gpu = sum(gpu_values) / len(gpu_values) if gpu_values else 0.0
                peak_gpu = max(gpu_values) if gpu_values else 0.0
                
                pdf.set_font("helvetica", size=9)
                pdf.cell(0, 8, f"Average GPU Usage: {avg_gpu:.1f}% | Peak Usage: {peak_gpu:.1f}%", ln=True)
                if os.path.exists(gpu_chart_path): os.unlink(gpu_chart_path)

        pdf.ln()
        pdf.set_font("helvetica", 'B', 14)
        pdf.set_fill_color(46, 139, 87)
        pdf.set_text_color(255, 255, 255)
        total_label = "TOTAL CUMULATIVE EMISSIONS" if all_runs else "TOTAL RUN EMISSIONS"
        pdf.cell(0, 15, f"{total_label}: {total_sum:.8f} gCO2", border=1, fill=True, align='C', ln=True)

        if comparison is not None:
            r1 = comparison.get("func1", {})
            r2 = comparison.get("func2", {})
            pdf.ln()
            pdf.set_font("helvetica", 'B', 12)
            pdf.set_text_color(0, 0, 0)
            pdf.cell(0, 10, "Comparison Analysis", ln=True, fill=True)
            pdf.set_font("helvetica", 'B', 9)
            pdf.set_fill_color(200, 220, 200)
            pdf.cell(50, 10, "Function",     border=1, fill=True)
            pdf.cell(35, 10, "Duration(s)",  border=1, fill=True)
            pdf.cell(35, 10, "Avg CPU(%)",   border=1, fill=True)
            pdf.cell(50, 10, "Carbon(gCO2)", border=1, fill=True, ln=True)
            pdf.set_font("helvetica", size=9)
            pdf.cell(50, 8, r1.get("func_name", ""), border=1)
            pdf.cell(35, 8, f"{r1.get('duration', 0):.4f}", border=1)
            pdf.cell(35, 8, f"{r1.get('avg_cpu', 0):.1f}", border=1)
            pdf.cell(50, 8, f"{r1.get('carbon', 0):.8f}", border=1, ln=True)
            pdf.cell(50, 8, r2.get("func_name", ""), border=1)
            pdf.cell(35, 8, f"{r2.get('duration', 0):.4f}", border=1)
            pdf.cell(35, 8, f"{r2.get('avg_cpu', 0):.1f}", border=1)
            pdf.cell(50, 8, f"{r2.get('carbon', 0):.8f}", border=1, ln=True)

        if history:
            pdf.ln()
            pdf.set_font("helvetica", 'B', 12)
            pdf.set_text_color(0, 0, 0)
            pdf.cell(0, 10, "Performance Insights", ln=True, fill=True)
            pdf.set_font("helvetica", 'B', 9)
            pdf.set_fill_color(240, 240, 200)
            pdf.cell(60, 10, "Function", border=1, fill=True)
            pdf.cell(40, 10, "Avg CPU", border=1, fill=True)
            pdf.cell(40, 10, "Duration", border=1, fill=True)
            pdf.cell(50, 10, "Recommendation", border=1, fill=True, ln=True)
            pdf.set_font("helvetica", size=8)
            
            try:
                core_count = int(cpu_info.get("cores", 1)) if isinstance(cpu_info, dict) and cpu_info.get("cores") else 1
                if core_count <= 0:
                    core_count = 1
            except (ValueError, TypeError):
                core_count = 1
            single_core_threshold = 100.0 / float(core_count)
            
            for row in history[-5:]:
                try:
                    func_name = row[1][:15] + "..." if len(row[1]) > 15 else row[1]
                    duration = float(row[2])
                    avg_cpu = float(row[5])
                    
                    # --- Balanced Insight Engine ---
                    recommendation = "Optimal"
                    
                    # 1. Critical Duration (Time is the biggest carbon factor)
                    if duration > 10.0:
                        recommendation = "Check I/O bottlenecks"
                    elif duration > 3.0:
                        recommendation = "Try async implementation"
                    
                    # 2. Strategic CPU Utilization
                    elif avg_cpu > 50.0:
                        recommendation = "High Multi-Core Load"
                    elif avg_cpu > 25.0:
                        recommendation = "High CPU: Optimize loops"
                    elif (single_core_threshold * 0.7) <= avg_cpu <= (single_core_threshold * 1.3):
                        # Task is hitting 1 full core (common in Python due to GIL)
                        recommendation = "Single-Thread Intensive"
                    elif avg_cpu < 1.0:
                        recommendation = "Low CPU: Try batching"
                    
                    pdf.cell(60, 8, func_name, border=1)
                    pdf.cell(40, 8, f"{avg_cpu:.1f}%", border=1)
                    pdf.cell(40, 8, f"{duration:.2f}s", border=1)
                    pdf.cell(50, 8, recommendation, border=1, ln=True)
                except Exception as e:
                    logger.debug(f"Row {row} formatting skipped: {e}")
                    continue

        if api_key and history:
            ai_text = get_gemini_insights(api_key, cpu_info, gpu_info, history, region_code)
            if ai_text:
                pdf.add_page()
                pdf.set_font("helvetica", 'B', 16)
                pdf.set_text_color(46, 139, 87)
                pdf.cell(0, 15, "EcoTrace AI Insights (Beta)", ln=True, align='C')
                pdf.ln()
                pdf.set_fill_color(240, 255, 240)
                pdf.set_font("helvetica", 'I', 10)
                pdf.set_text_color(40, 40, 40)
                clean_ai_text = ai_text.replace("**", "").replace("*", "").replace("`", "")
                pdf.multi_cell(0, 8, sanitize_for_pdf(clean_ai_text), border=1, fill=True)

        pdf.output(filename)
        logger.info(f"Report saved: {filename}")

    except Exception as e:
        logger.error(f"PDF Error during generation and saving: {str(e)}")
        raise ReportGenerationError(f"Failed to generate PDF: {str(e)}") from e
