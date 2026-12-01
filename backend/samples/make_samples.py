"""Write the synthetic demo manuscripts. All studies and numbers are invented.

Run from backend/: .venv/bin/python samples/make_samples.py
"""
from pathlib import Path

import pymupdf as fitz

NOTE = "Synthetic demo manuscript for software testing. The study and all data are invented."

SAMPLES = {
    "01_amj_fit_empirical": [
        ("Title", "Manager Check-ins and Employee Voice in Hybrid Teams: A Field Study"),
        ("Abstract", "Organizations increasingly rely on hybrid teams, yet we know little about how managers keep employees speaking up. Drawing on social exchange theory, we argue that frequent manager check-ins raise psychological safety, which in turn increases employee voice. We test our hypotheses with a three-wave survey of 412 employees in 78 teams at six firms. Check-in frequency was positively related to voice through psychological safety, and the indirect effect was stronger in teams with more remote days. We discuss contributions to theory on voice and leadership."),
        ("Keywords", "employee voice, psychological safety, hybrid teams, leadership"),
        ("1. Introduction", "Employee voice, the discretionary expression of ideas and concerns about work, helps organizations detect problems early and adapt their strategy. Hybrid work removes many of the informal moments in which employees test whether it is safe to speak. Managers have responded with scheduled check-ins, but evidence on whether these conversations matter is thin. Prior research on leadership has mostly examined co-located teams, where supervisors can read cues and respond immediately. We ask whether the frequency of manager check-ins is associated with employee voice in hybrid teams, why this association arises, and when it is strongest. We contribute to theory on voice by identifying a routine managerial practice that shapes it, and to research on hybrid work by specifying a boundary condition."),
        ("2. Theory and Hypotheses", "Social exchange theory holds that employees reciprocate investments made in them. A check-in signals that a manager is willing to spend time on an employee and to hear difficult information. Repeated signals of this kind should raise psychological safety, the shared belief that interpersonal risk taking will not be punished. Employees who feel safe are more willing to voice. Hypothesis 1: Check-in frequency is positively related to employee voice. Hypothesis 2: Psychological safety mediates this relationship. Because remote days reduce other sources of reassurance, each check-in should carry more information when teams are dispersed. Hypothesis 3: The indirect relationship is stronger when the team works more days remotely."),
        ("3. Methods", "We collected data from six firms in software, logistics and financial services. Human resource departments invited 603 employees in intact teams to take part; 412 respondents completed all three survey waves, a response rate of 68 percent, nested in 78 teams. Waves were separated by four weeks. Check-in frequency was measured at the first wave as the number of one-to-one conversations in the past month. Psychological safety was measured at the second wave with a seven item scale (alpha = .86). Voice was rated by each supervisor at the third wave with a six item scale (alpha = .90). We controlled for tenure, team size, job level and remote days. We also conducted 24 interviews to check that the survey items matched how participants described their work. We estimated multilevel path models with employees nested in teams and used Monte Carlo confidence intervals for indirect effects."),
        ("4. Results", "Confirmatory factor analysis supported the distinctiveness of the measures. The sample size was N = 412 at the individual level. Check-in frequency was positively related to supervisor rated voice (b = 0.17, p < .01), supporting Hypothesis 1. Check-in frequency predicted psychological safety (b = 0.22, p < .001), and psychological safety predicted voice (b = 0.31, p < .001). The indirect effect was 0.07 with a 95 percent confidence interval from 0.03 to 0.11, supporting Hypothesis 2. Remote days moderated the first stage of the indirect effect (b = 0.06, p < .05). The indirect effect was 0.10 at high levels of remote work and 0.04 at low levels, supporting Hypothesis 3. Results were similar without control variables."),
        ("5. Discussion", "Our findings suggest that a modest and inexpensive managerial routine is linked to whether employees speak up. For theory, the results indicate that voice depends on repeated exchange and not only on stable leader traits. For practice, managers of hybrid teams may protect time for regular conversations, particularly where employees are rarely in the office. The study has limits. Check-in frequency was not manipulated, so causal conclusions require a field experiment. The firms came from one country, and supervisors who check in often may also rate voice more generously. Future work could examine the content of check-ins and their effects on turnover and commitment."),
    ],
    "02_conceptual_management": [
        ("Title", "Rethinking Managerial Attention: A Conceptual Framework"),
        ("Abstract", "We develop a theoretical framework explaining how managers and boards allocate attention across competing strategic issues in organizations. We offer propositions and discuss implications for firm strategy and leadership."),
        ("1. Introduction", "Managers face more strategic issues than they can consider. Organizations that attend to the wrong issues may miss threats to the firm. Existing theory describes attention as scarce but says less about how it moves between issues. " * 6),
        ("2. A Framework of Attention", "We argue that attention follows salience, accountability and routine. Leaders notice what is vivid, boards review what they are accountable for, and teams return to what their procedures place before them. These forces interact in ways that current theory does not capture. " * 6),
        ("3. Propositions", "Proposition 1: Issue salience raises the share of managerial attention an issue receives. Proposition 2: Accountability to stakeholders strengthens this effect. Proposition 3: Organizational routines dampen it. " * 6),
        ("4. Discussion", "The framework suggests new directions for theory on corporate governance and strategy. Empirical tests are left to future work. " * 6),
    ],
    "03_off_topic_empirical": [
        ("Title", "Lightweight Convolutional Networks for Leaf Disease Detection"),
        ("Abstract", "We present a compact convolutional network that detects disease in photographs of crop leaves on low power devices. On a sample of 18000 images the model reaches high accuracy with few parameters."),
        ("1. Introduction", "Plant disease reduces harvests. Image classifiers can help identify symptoms early, but large models do not run on inexpensive hardware. We study architectural theory for compact networks. " * 6),
        ("2. Methods", "We trained depthwise separable convolutions on a sample of 18000 labelled images with random cropping and colour augmentation. Each experiment was repeated five times. " * 6),
        ("3. Results", "The compact network reached 94 percent accuracy on held out images and used a fraction of the memory of the baseline. " * 6),
        ("4. Discussion", "Compact models make field deployment practical. Performance under poor lighting remains a limitation. " * 6),
    ],
}


def write(path: Path, sections) -> None:
    doc = fitz.open()
    blocks = [("note", NOTE)] + sections
    page, y = None, 0
    for heading, text in blocks:
        parts = [] if heading in ("note", "Title") else [(heading, 12.5, "hebo")]
        parts.append((text, 16, "hebo") if heading == "Title" else (text, 8 if heading == "note" else 10.5, "helv"))
        for content, size, font in parts:
            lines, line = [], ""
            for word in content.split():
                trial = f"{line} {word}".strip()
                if fitz.get_text_length(trial, fontname=font, fontsize=size) > 468 and line:
                    lines.append(line)
                    line = word
                else:
                    line = trial
            for ln in lines + [line]:
                if page is None or y > 760:
                    page, y = doc.new_page(), 72
                page.insert_text((64, y), ln, fontname=font, fontsize=size)
                y += size * 1.45
            y += 7
    doc.save(path)


if __name__ == "__main__":
    here = Path(__file__).parent
    for name, sections in SAMPLES.items():
        write(here / f"{name}.pdf", sections)
        details = dict(sections)
        (here / f"{name}.txt").write_text(
            f"TITLE\n{details['Title']}\n\nABSTRACT\n{details['Abstract']}\n\nKEYWORDS\n{details.get('Keywords', '')}\n")
        print("wrote", name)
