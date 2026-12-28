/* Display only estimates and risk counts already computed by SAS. */
data linepoints;
 set km(in=curve) riskset(in=at);
 if curve and _censor_=1 then cens=survival;
run;
proc sql noprint;
 create table graphdata as select p.*,a.groupname from linepoints p inner join arms a
 on a.trtn=p.trtn order by a.trtn,p.y,p._censor_;
 select strip(put(day,best32.)) into :times separated by ' ' from ticks order by pos;
quit;
ods listing gpath='.' style=htmlblue image_dpi=150;
ods graphics on / reset=all imagefmt=png imagename="figure" width=8in height=5in noborder;
title2 font="Microsoft YaHei" height=11pt "Kaplan-Meier  /  无事件概率";
proc sgplot data=graphdata noborder;
 styleattrs datacontrastcolors=(cx146D73 cx8A4E9F) datalinepatterns=(solid shortdash);
 step x=y y=survival / group=groupname name='km' lineattrs=(thickness=2.4);
 scatter x=y y=cens / group=groupname markerattrs=(symbol=plus size=10);
 xaxistable atrisk / x=day class=groupname location=outside position=bottom
   valueattrs=(size=9) labelattrs=(family="Microsoft YaHei" size=9) title='Number at risk';
 keylegend 'km' / title='' noborder valueattrs=(family="Microsoft YaHei" size=10);
 xaxis values=(&times) label=__XLABEL__ labelattrs=(family="Microsoft YaHei" size=10);
 yaxis values=(0 to 1 by .2) grid label='Survival probability';
run;
%step(sgplot);
ods graphics off;
ods listing close;
title;footnote;
