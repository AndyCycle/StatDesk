/* Selection precedes all subject and endpoint checks. */
%macro select_pop;
data cohort;
 set sd_input1;
 if &filter;
run;
%step(filter);
%global n_selected n_input n_groups;
proc sql noprint;
  select count(*) into :n_input trimmed from sd_input1;
  select count(*) into :n_selected trimmed from cohort;
quit;
%if &n_selected=0 %then %fail(NO_ROWS);
%if &tool ne qc and &tool ne mmrm %then %do;
  proc sql noprint;
    select count(distinct &subject),count(&arm),count(distinct &arm),max(lengthn(&arm))
    into :n_ids trimmed,:nonmiss trimmed,:n_groups trimmed,:max_arm trimmed from cohort;
  quit;
  %if &n_ids ne &n_selected %then %fail(BAD_ID);
  %if &nonmiss ne &n_selected or &n_groups>12 or &max_arm>100 %then %fail(BAD_GROUP);
  %if &tool=baseline or &tool=ae %then %do;
    proc sql noprint;
      select count(*) into :reserved trimmed from cohort where &arm='总体';
    quit;
    %if &reserved %then %fail(RESERVED);
  %end;
%end;
%mend;
%select_pop;
