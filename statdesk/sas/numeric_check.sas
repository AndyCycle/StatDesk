/* The two values for each key were independently supplied. Both data columns
   are staged as character fields, never interpolated into this program. */
data checks(keep=metric reported independent delta decision)
     original(keep=metric reported)
     replicate(keep=metric independent);
 set sd_input1;
 length metric $32 decision $5;
 metric=c001;
 reported=input(c002,?? best32.);
 independent=input(c003,?? best32.);
 if missing(reported) or missing(independent) then do;
   put 'SD_FAIL:QC_INPUT'; abort cancel;
 end;
 delta=independent-reported;
 decision=ifc(abs(delta)<=1e-8,'MATCH','DIFF');
run;
%step(qc_input);
ods listing;
proc compare base=original compare=replicate method=absolute criterion=1e-8 noprint;
 id metric;
 var reported;
 with independent;
run;
%let qcinfo=&sysinfo;
%put SD_NUMERIC SYSINFO=&qcinfo;
%step(numeric_compare);
ods listing close;
data qc_status;
 set checks end=last;
 mismatches+(decision='DIFF');
 if last;
 if (mismatches=0) ne (&qcinfo=0) then do;
    put 'SD_FAIL:QUALITY'; abort cancel;
 end;
 length state $8;
 state=ifc(mismatches=0,'match','mismatch');
run;
%dump(qc_status,state mismatches);
%dump(checks,metric reported :best32. independent :best32. delta :best32. decision);
