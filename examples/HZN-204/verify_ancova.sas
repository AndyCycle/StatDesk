/* HZN-204 mock protocol v1.0. Cross-check CHG using original CSV and PROC REG.
   Run in a fresh batch folder containing ADSL.csv. No production analysis modules are required. */
options nodate nonumber;
%macro qc_input;
 %if %sysfunc(fileref(adslcsv)) ne 0 %then %do;
   filename adslcsv 'ADSL.csv' encoding='utf-8';
 %end;
%mend;
%qc_input;
data qc_records;
 length id $32 planned actual $40 fas saf $4 sex $8 response $4;
 infile adslcsv dsd dlm=',' firstobs=2 truncover;
 input id :$32. planned :$40. actual :$40. fas :$4. saf :$4. age sex :$8. bmi
       baseline week12 raw_change response :$4. time censored;
 if fas='Y';
 if planned not in ('安慰剂组','试验组') or missing(id) then abort cancel;
 active=(planned='试验组');
 if nmiss(baseline,week12,raw_change) then delete;
 change=week12-baseline;
 if abs(change-raw_change)>1e-9 then abort cancel;
run;
proc sql noprint;
 select count(*),count(distinct id),sum(active) into :rows trimmed,:subjects trimmed,:treated trimmed
 from qc_records;
quit;
ods output ParameterEstimates=independent;
proc reg data=qc_records;
 model change=active baseline / clb alpha=0.05;
run;
quit;
data _null_;
 set independent;
 if upcase(variable)='ACTIVE';
 if &rows ne &subjects or nmiss(estimate,stderr,LowerCL,UpperCL,Probt)>0 then abort cancel;
 file 'qc_ancova.tsv' dsd dlm='09'x encoding='utf-8';
 n=&subjects;nt=&treated;
 put n nt Estimate :best32. StdErr :best32. LowerCL :best32. UpperCL :best32. Probt :best32.;
run;
