/* Only anonymous IDs and controlled routing codes reach this program. */
data intake_results;
 set sd_input1;
 length department $3;
 department=c002;
 hit1=(c004=c003);
 hit2=(c005=c003);
 same_route=(c004=c005);
 single=(index(c003,'+')=0 and c003 not in ('manual','clarify','external','progress'));
 correct1=(single and c006=c003);
 correct2=(single and c007=c003);
 both_called=(c006 ne 'not-called' and c007 ne 'not-called');
 same_suggestion=(both_called and c006=c007);
 unexpected=(c003 in ('manual','clarify','external','progress') and
            (c004 not in ('manual','clarify','external','progress') or
             c005 not in ('manual','clarify','external','progress')));
 missed_case=(c003='external' and (c004 ne 'external' or c005 ne 'external'));
run;
%step(intake_results);
%dump(intake_results,c001 department c003 c004 c005 c006 c007 unexpected missed_case);

proc summary data=intake_results;
 class department;
 types () department;
 output out=totals
   sum(hit1 hit2 same_route single correct1 correct2 both_called same_suggestion unexpected missed_case)
     = hit1 hit2 same_route single correct1 correct2 both_called same_suggestion unexpected missed_case;
run;
%step(intake_totals);
data intake_summary;
 set totals;
 if missing(department) then department='ALL';
 count=_freq_;
run;
%step(intake_summary);
%dump(intake_summary,department count hit1 hit2 same_route single correct1 correct2 both_called same_suggestion unexpected missed_case);

ods html file='tfl.html' style=journal encoding='utf-8';
title1 "工单分流与重复性 / &intake_title / SAS &sd_job";
title2 "最终分流按整条工单与预先标注的完整类别或方法清单比对";
footnote1 "两轮分别按原顺序和逆序运行。一致只表示两轮相同，仍须核对预期。";
footnote2 "误提议指预期无需分析却至少一轮建议了分析方法。漏转介指至少一轮未识别需转专用系统的个例指令。";
proc report data=intake_summary nowd;
 columns department count hit1 hit2 same_route unexpected missed_case;
 define department / display "部门";
 define count / display "工单数";
 define hit1 / display "正序命中";
 define hit2 / display "逆序命中";
 define same_route / display "两轮一致";
 define unexpected / display "误提议";
 define missed_case / display "漏转介";
run;
%step(route_report);

title2 "本机模型原始建议。单方法命中以预期只有一种方法的全部工单为分母";
footnote1 "原始建议一致以两轮均调用模型的工单为分母。多方法工单只在上一表按完整清单考核。";
footnote2 "未调用时不计入单方法命中。模型只提供建议，未执行分析或写入项目。";
proc report data=intake_summary nowd;
 columns department single correct1 correct2 both_called same_suggestion;
 define department / display "部门";
 define single / display "预期单方法";
 define correct1 / display "正序命中";
 define correct2 / display "逆序命中";
 define both_called / display "两轮均调用";
 define same_suggestion / display "原始建议一致";
run;
%step(model_report);

title2 "逐项复核。按代号回到受控的原始标注表核实偏差";
footnote1 "manual 人工处理，clarify 需澄清，external 转专用系统，progress 查进度。";
footnote2 "模型列中 not-called 表示未调用，answer 表示未建议具体统计方法。";
proc report data=intake_results nowd;
 columns c001 department c003 c004 c005 c006 c007 unexpected missed_case;
 define c001 / display "工单代号";
 define department / display "部门";
 define c003 / display "人工标注";
 define c004 / display "正序分流";
 define c005 / display "逆序分流";
 define c006 / display "正序模型";
 define c007 / display "逆序模型";
 define unexpected / display "误提议";
 define missed_case / display "漏转介";
run;
%step(details_report);
ods html close;
title;
footnote;
