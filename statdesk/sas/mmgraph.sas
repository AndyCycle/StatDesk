ods listing gpath='.' style=htmlblue image_dpi=150;
ods graphics on / reset=all imagefmt=png imagename="figure" width=8in height=4.7in noborder;
title2 font="Microsoft YaHei" height=11pt "MMRM  /  各访视调整均值与 95% 置信区间";
proc sgplot data=estimates noborder;
 styleattrs datacontrastcolors=(cx146D73 cx8A4E9F);
 series x=visit_name y=estimate / group=groupname groupdisplay=cluster clusterwidth=.11 name='groups' lineattrs=(thickness=2.3);
 scatter x=visit_name y=estimate / group=groupname groupdisplay=cluster clusterwidth=.11 yerrorlower=lower yerrorupper=upper
   markerattrs=(symbol=circlefilled size=8) errorbarattrs=(thickness=1.4);
 keylegend 'groups' / title='' noborder valueattrs=(family="Microsoft YaHei" size=10);
 xaxis type=discrete discreteorder=data offsetmin=.08 offsetmax=.08 label='访视' valueattrs=(family="Microsoft YaHei" size=10)
   labelattrs=(family="Microsoft YaHei" size=10);
 yaxis grid label=__XLABEL__ labelattrs=(family="Microsoft YaHei" size=10);
run;
%step(sgplot);
ods graphics off;
ods listing close;
title;footnote;
