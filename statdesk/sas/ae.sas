/* Subject-level denominators and SOC/PT deduplication, including zero cells. */
%macro safety;
proc sql noprint;
 select count(distinct &subject), count(*) into :unique_id trimmed, :all_n trimmed from sd_input1;
 select count(*) into :flag_n trimmed from sd_input2 where &teae=&teae_value;
 select count(*) into :invalid trimmed from sd_input2 a left join sd_input1 b
   on a.&ae_subject=b.&subject where a.&teae=&teae_value and
   (missing(a.&ae_subject) or missing(b.&subject));
quit;
%if &unique_id ne &all_n or &invalid>0 %then %fail(AE_LINK);
%if &flag_n=0 %then %fail(AE_FLAG);
proc sql;
 create table matched as
 select a.&ae_subject as sid,a.&soc as category,a.&term as pt,b.&arm as groupname0
 from sd_input2 a inner join cohort b on a.&ae_subject=b.&subject
 where a.&teae=&teae_value;
quit;
%step(join);
data denom;
 set cohort;
 length groupname $100;
 total=0;groupname=&arm;output;
 total=1;groupname='总体';output;
run;
data details;
 length sc ptname $500 groupname $100;
 set matched;
 if missing(category) or missing(pt) or lengthn(category)>500 or lengthn(pt)>500 then do;
   put 'SD_FAIL:AE_LINK';abort cancel;
 end;
 do total=0 to 1;
   if total then groupname='总体';else groupname=groupname0;
   level=0;sc=' ';ptname=' ';output;
   level=1;sc=category;output;
   level=2;ptname=pt;output;
 end;
run;
proc sql noprint;
 select count(distinct sid),count(*) into :affected trimmed,:events trimmed from matched;
 create table groups as select total,groupname,count(*) as denom from denom group by total,groupname;
 create table concepts as select distinct level,sc,ptname from details;
 select count(*) into :concept_n trimmed from concepts;
quit;
%if &concept_n>5000 %then %fail(LEVELS);
%if &events=0 %then %do;
  proc sql; insert into concepts values(0,' ',' ');quit;
%end;
proc sql;
 create table counts as
 select total, groupname,level,sc,ptname,count(distinct sid) as n,count(*) as frequency
 from details group by total,groupname,level,sc,ptname;
 create table grid as select * from groups,concepts;
 create table joined as
 select a.*,coalesce(b.n,0) as n, coalesce(b.frequency,0) as frequency
 from grid a left join counts b on a.total=b.total and a.groupname=b.groupname
 and a.level=b.level and a.sc=b.sc and a.ptname=b.ptname
 order by a.sc,a.level,a.ptname,a.total,a.groupname;
quit;
%step(aecounts);
data safety;
 set joined;
 length c1 c2 $500 c3 $100 c4 c5 c6 $50;
 c1=sc;c2=ptname;
 if level=0 then c1='任何 TEAE';
 if level<=1 then c2='合计';
 c3=groupname;c4=strip(put(denom,12.));c5=%pct(n,denom);c6=strip(put(frequency,12.));
 if n>denom or n>frequency or (level=0 and total=1 and (n ne &affected or frequency ne &events))
 then do; put 'SD_FAIL:QUALITY';abort cancel;end;
run;
data metrics;
 length label $100 value $200;
 %metric(安全集人数,put(&n_selected,12.));%metric(事件记录,put(&events,12.));
 %metric(发生人数,put(&affected,12.));%metric(发生率,put(&affected/&n_selected,percent10.1));
run;
data numbers;
 length key $32 raw 8;
 %number(subjects,&n_selected);%number(affected,&affected);%number(events,&events);
 %number(outside,&flag_n-&events);
run;
%dump(joined,total groupname level sc ptname denom n frequency);
%mend;
%safety;
