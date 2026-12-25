/*
 * Copyright (C) 1984-2026  Mark Nudelman
 *
 * You may distribute under the terms of either the GNU General Public
 * License or the Less License, as specified in the README file.
 *
 * For more information, see the README file.
 */

/*
 * Routines to do pattern matching.
 */

#include "less.h"
#include "charset.h"

extern int caseless;
extern int is_caseless;
extern int utf_mode;
extern int sigs;

#if HAVE_PCRE2
/*
 * What abort_callout needs to know about a match.
 */
struct match_work
{
	uintmax *left;    /* as match_pattern1's work_left */
	PCRE2_SIZE pos;   /* where in the text the match was at the last call */
};

/*
 * pcre2_match calls this before each item of the pattern that it tries
 * (because of PCRE2_AUTO_CALLOUT).  Stop the match if the user has pressed ^C,
 * or if it has used up its work.
 *   data: points to the match's struct match_work.
 * Returns 0 to go on with the match, or an error that pcre2_match then returns.
 */
static int abort_callout(pcre2_callout_block *block, void *data)
{
	struct match_work *work = (struct match_work *) data;

	if (ABORT_SIGS())
	{
		return (PCRE2_ERROR_CALLOUT);
	}
	if (work->left != NULL)
	{
		/* Trying an item takes about as long as reading 4 more chars. */
		uintmax used = 4;
		if (block->current_position > work->pos)
		{
			used += block->current_position - work->pos;
		}
		work->pos = block->current_position;
		if (used >= *work->left)
		{
			*work->left = 0;
			return (PCRE2_ERROR_CALLOUT);
		}
		*work->left -= used;
	}
	return (0);
}

/*
 * Return the context for pcre2_match, which tells it to call abort_callout.
 *   work: what to pass to abort_callout.
 */
static pcre2_match_context * match_context(struct match_work *work)
{
	static pcre2_match_context *mcontext = NULL;

	if (mcontext == NULL)
	{
		mcontext = pcre2_match_context_create(NULL);
	}
	if (mcontext != NULL)
	{
		pcre2_set_callout(mcontext, abort_callout, work);
	}
	return (mcontext);
}
#endif

/*
 * Compile a search pattern, for future use by match_pattern.
 */
static int compile_pattern2(constant char *pattern, int search_type, PATTERN_TYPE *comp_pattern, int show_error)
{
	if (search_type & SRCH_NO_REGEX)
		return (0);
  {
#if HAVE_GNU_REGEX
	struct re_pattern_buffer *comp = (struct re_pattern_buffer *)
		ecalloc(1, sizeof(struct re_pattern_buffer));
	re_set_syntax(RE_SYNTAX_POSIX_EXTENDED);
	if (re_compile_pattern(pattern, strlen(pattern), comp))
	{
		free(comp);
		if (show_error)
			error(LM(Invalid_pattern), NULL_PARG);
		return (-1);
	}
	if (*comp_pattern != NULL)
	{
		regfree(*comp_pattern);
		free(*comp_pattern);
	}
	*comp_pattern = comp;
#endif
#if HAVE_POSIX_REGCOMP
	regex_t *comp = (regex_t *) ecalloc(1, sizeof(regex_t));
	if (regcomp(comp, pattern, REGCOMP_FLAG | (is_caseless ? REG_ICASE : 0)))
	{
		free(comp);
		if (show_error)
			error(LM(Invalid_pattern), NULL_PARG);
		return (-1);
	}
	if (*comp_pattern != NULL)
	{
		regfree(*comp_pattern);
		free(*comp_pattern);
	}
	*comp_pattern = comp;
#endif
#if HAVE_PCRE
	constant char *errstring;
	int erroffset;
	PARG parg;
	pcre *comp = pcre_compile(pattern,
			((utf_mode) ? PCRE_UTF8 | PCRE_NO_UTF8_CHECK : 0) |
			(is_caseless ? PCRE_CASELESS : 0),
			&errstring, &erroffset, NULL);
	if (comp == NULL)
	{
		parg.p_string = (char *) errstring;
		if (show_error)
			error("%s", &parg);
		return (-1);
	}
	*comp_pattern = comp;
#endif
#if HAVE_PCRE2
	int errcode;
	PCRE2_SIZE erroffset;
	PARG parg;
	uint32_t options = ((utf_mode) ? PCRE2_UTF | PCRE2_NO_UTF_CHECK : 0) |
			(is_caseless ? PCRE2_CASELESS : 0);
	pcre2_code *comp = pcre2_compile((PCRE2_SPTR)pattern, strlen(pattern),
			options | PCRE2_AUTO_CALLOUT, &errcode, &erroffset, NULL);
	if (comp == NULL)
	{
		/* Perhaps the pattern is too large only because of the callouts. */
		comp = pcre2_compile((PCRE2_SPTR)pattern, strlen(pattern),
			options, &errcode, &erroffset, NULL);
	}
	if (comp == NULL)
	{
		if (show_error)
		{
			char msg[160];
			pcre2_get_error_message(errcode, (PCRE2_UCHAR*)msg, sizeof(msg));
			parg.p_string = msg;
			error("%s", &parg);
		}
		return (-1);
	}
	*comp_pattern = comp;
#endif
#if HAVE_RE_COMP
	PARG parg;
	if ((parg.p_string = re_comp(pattern)) != NULL)
	{
		if (show_error)
			error("%s", &parg);
		return (-1);
	}
	*comp_pattern = 1;
#endif
#if HAVE_REGCMP
	char *comp;
	if ((comp = regcmp(pattern, 0)) == NULL)
	{
		if (show_error)
			error(LM(Invalid_pattern), NULL_PARG);
		return (-1);
	}
	if (comp_pattern != NULL)
		free(*comp_pattern);
	*comp_pattern = comp;
#endif
#if HAVE_V8_REGCOMP
	struct regexp *comp;
	reg_show_error = show_error;
	comp = regcomp(pattern);
	reg_show_error = 1;
	if (comp == NULL)
	{
		/*
		 * regcomp has already printed an error message 
		 * via regerror().
		 */
		return (-1);
	}
	if (*comp_pattern != NULL)
		free(*comp_pattern);
	*comp_pattern = comp;
#endif
  }
	return (0);
}

/*
 * Like compile_pattern2, but convert the pattern to lowercase if necessary.
 */
public int compile_pattern(constant char *pattern, int search_type, int show_error, PATTERN_TYPE *comp_pattern)
{
	int result;

#if RE_HANDLES_CASELESS
	if (caseless != OPT_ONPLUS || (!(search_type & SRCH_NO_REGEX)))
#else
	if (caseless != OPT_ONPLUS)
#endif
	{
		result = compile_pattern2(pattern, search_type, comp_pattern, show_error);
	} else
	{
		char *cvt_pattern = (char*) ecalloc(1, cvt_length(strlen(pattern), CVT_TO_LC));
		cvt_text(cvt_pattern, pattern, NULL, NULL, CVT_TO_LC);
		result = compile_pattern2(cvt_pattern, search_type, comp_pattern, show_error);
		free(cvt_pattern);
	}
	return (result);
}

/*
 * Forget that we have a compiled pattern.
 */
public void uncompile_pattern(PATTERN_TYPE *pattern)
{
#if HAVE_GNU_REGEX
	if (*pattern != NULL)
	{
		regfree(*pattern);
		free(*pattern);
	}
	*pattern = NULL;
#endif
#if HAVE_POSIX_REGCOMP
	if (*pattern != NULL)
	{
		regfree(*pattern);
		free(*pattern);
	}
	*pattern = NULL;
#endif
#if HAVE_PCRE
	if (*pattern != NULL)
		pcre_free(*pattern);
	*pattern = NULL;
#endif
#if HAVE_PCRE2
	if (*pattern != NULL)
		pcre2_code_free(*pattern);
	*pattern = NULL;
#endif
#if HAVE_RE_COMP
	*pattern = 0;
#endif
#if HAVE_REGCMP
	if (*pattern != NULL)
		free(*pattern);
	*pattern = NULL;
#endif
#if HAVE_V8_REGCOMP
	if (*pattern != NULL)
		free(*pattern);
	*pattern = NULL;
#endif
}

#if 0
/*
 * Can a pattern be successfully compiled?
 */
public int valid_pattern(char *pattern)
{
	PATTERN_TYPE comp_pattern;
	int result;

	SET_NULL_PATTERN(comp_pattern);
	result = compile_pattern2(pattern, 0, &comp_pattern, 0);
	if (result != 0)
		return (0);
	uncompile_pattern(&comp_pattern);
	return (1);
}
#endif

/*
 * Is a compiled pattern null?
 */
public lbool is_null_pattern(PATTERN_TYPE pattern)
{
#if HAVE_GNU_REGEX
	return (pattern == NULL);
#endif
#if HAVE_POSIX_REGCOMP
	return (pattern == NULL);
#endif
#if HAVE_PCRE
	return (pattern == NULL);
#endif
#if HAVE_PCRE2
	return (pattern == NULL);
#endif
#if HAVE_RE_COMP
	return (pattern == 0);
#endif
#if HAVE_REGCMP
	return (pattern == NULL);
#endif
#if HAVE_V8_REGCOMP
	return (pattern == NULL);
#endif
#if NO_REGEX
	return (pattern == NULL);
#endif
}
/*
 * Simple pattern matching function.
 * It supports no metacharacters like *, etc.
 */
static int match(constant char *pattern, size_t pattern_len, constant char *buf, int buf_len, constant char ***sp, constant char ***ep, int nsubs)
{
	constant char *pp;
	constant char *lp;
	constant char *pattern_end = pattern + pattern_len;
	constant char *buf_end = buf + buf_len;

	(void) nsubs;
	for ( ;  buf < buf_end;  buf++)
	{
		for (pp = pattern, lp = buf;  ;  pp++, lp++)
		{
			char cp = *pp;
			char cl = *lp;
			if (caseless == OPT_ONPLUS && ASCII_IS_UPPER(cp))
				cp = ASCII_TO_LOWER(cp);
			if (cp != cl)
				break;
			if (pp == pattern_end || lp == buf_end)
				break;
		}
		if (pp == pattern_end)
		{
			*(*sp)++ = buf;
			*(*ep)++ = lp;
			return (1);
		}
	}
	**sp = **ep = NULL;
	return (0);
}

/*
 * Perform a pattern match with the previously compiled pattern.
 * Set sp[0] and ep[0] to the start and end of the matched string.
 * Set sp[i] and ep[i] to the start and end of the i-th matched subpattern.
 * Subpatterns are defined by parentheses in the regex language.
 *   notbol: the text doesn't start at the beginning of a line, so ^ shouldn't match there.
 *   noteol: the text doesn't stop at the end of a line, so $ shouldn't match there.
 *   work_left: how much work the match may take, or NULL if that has no limit.
 *           Reading a char of the text once is 1 unit; that takes about 1 ns.
 *           The work done is subtracted.  At 0, the match stops, and counts as
 *           not found.
 * {{ Only PCRE2 supports work_left.  noteol would need it: at each char of a
 *    long word, \S+$ reads the rest of the word before it fails, which can take
 *    minutes.  So, the other libraries support noteol only in part:
 *    with GNU and PCRE, only a match that starts at line_off counts then;
 *    with POSIX, $ still matches at the end of a match longer than 2 KiB;
 *    the rest ignore noteol. }}
 */
static lbool match_pattern1(PATTERN_TYPE pattern, constant char *tpattern, constant char *line, size_t aline_len, size_t line_off, constant char **sp, constant char **ep, int nsp, int notbol, int noteol, uintmax *work_left, int search_type)
{
	int matched;
	int line_len = (int) aline_len; /*{{type-issue}}*/

	(void) work_left;

#if NO_REGEX
	search_type |= SRCH_NO_REGEX;
#endif
	if (search_type & SRCH_NO_REGEX)
		matched = match(tpattern, strlen(tpattern), line + line_off, line_len - line_off, &sp, &ep, nsp);
	else
	{
#if HAVE_GNU_REGEX
	{
		struct re_registers search_regs;
		pattern->not_bol = notbol;
		pattern->not_eol = noteol;
		pattern->regs_allocated = REGS_UNALLOCATED;
		matched = re_search(pattern, line, line_len, line_off, (noteol) ? 0 : line_len - line_off, &search_regs) >= 0;
		if (matched)
		{
			*sp++ = line + search_regs.start[0];
			*ep++ = line + search_regs.end[0];
		}
	}
#endif
#if HAVE_POSIX_REGCOMP
	{
		#define RM_COUNT (NUM_SEARCH_COLORS+2)
		regmatch_t rm[RM_COUNT];
		int flags = (notbol) ? REG_NOTBOL : 0;
		constant char *line_end = line + line_len;
#ifdef REG_STARTEND
		flags |= REG_STARTEND;
#else
		line += line_off;
#endif
		for (;;)
		{
#ifdef REG_STARTEND
			rm[0].rm_so = line_off;
			rm[0].rm_eo = line_len;
#endif
			matched = !regexec(pattern, line, RM_COUNT, rm, flags);
			if (!noteol || (flags & REG_NOTEOL) || !matched || RM_EPTR(&rm[0], line) != line_end)
			{
				break;
			}
			/*
			 * This match may need $.  Without that, regexec may take time
			 * quadratic in the length of what matched, and can't be stopped.
			 * So, if that's long, let $ match.
			 */
			if (line_end - RM_PTR(&rm[0], line) > 2048)
			{
				break;
			}
			flags |= REG_NOTEOL;
		}
		if (matched)
		{
			int i;
			int ecount;
			for (ecount = RM_COUNT;  ecount > 0;  ecount--)
				if (RM_VALID(&rm[ecount-1]))
					break;
			if (ecount >= nsp)
				ecount = nsp-1;
			for (i = 0;  i < ecount;  i++)
			{
				if (!RM_VALID(&rm[i]))
				{
					*sp++ = *ep++ = line;
				} else
				{
					*sp++ = RM_PTR(&rm[i], line);
					*ep++ = RM_EPTR(&rm[i], line);
				}
			}
		}
	}
#endif
#if HAVE_PCRE
	{
		#define OVECTOR_COUNT ((3*NUM_SEARCH_COLORS)+3)
		int ovector[OVECTOR_COUNT];
		int flags = ((notbol) ? PCRE_NOTBOL : 0) | ((noteol) ? PCRE_NOTEOL | PCRE_ANCHORED : 0);
		int i;
		int ecount;
		int mcount = pcre_exec(pattern, NULL, line, line_len,
			line_off, flags, ovector, OVECTOR_COUNT);
		/*
		 * pcre_exec returns 0 if the match succeeded but ovector
		 * was too small to hold all the substrings; in that case
		 * the first OVECTOR_COUNT/3 pairs are set.
		 */
		if (mcount == 0)
			mcount = OVECTOR_COUNT/3;
		matched = (mcount > 0);
		ecount = nsp-1;
		if (ecount > mcount) ecount = mcount;
		for (i = 0;  i < ecount*2; )
		{
			if (ovector[i] < 0 || ovector[i+1] < 0)
			{
				*sp++ = *ep++ = line;
				i += 2;
			} else
			{
				*sp++ = line + ovector[i++];
				*ep++ = line + ovector[i++];
			}
		}
	}
#endif
#if HAVE_PCRE2
	{
		int flags = ((notbol) ? PCRE2_NOTBOL : 0) | ((noteol) ? PCRE2_NOTEOL : 0);
		int mcount;
		struct match_work work;
		pcre2_match_data *md = pcre2_match_data_create_from_pattern(pattern, NULL);
		/*
		 * If we're past the start of the line, an earlier match has made sure
		 * that it's valid UTF-8.  Checking the rest of a long line again for
		 * each of many matches takes most of the time.
		 * (With \C, a match may end inside a char: then let PCRE2 refuse to go on.)
		 */
		if (line_off > 0 && !IS_UTF8_TRAIL(line[line_off]))
		{
			flags |= PCRE2_NO_UTF_CHECK;
		}
		work.left = work_left;
		work.pos = line_off;
		mcount = pcre2_match(pattern, (PCRE2_SPTR)line, line_len,
			line_off, flags, md, match_context(&work));
		matched = (mcount > 0);
		if (matched)
		{
			PCRE2_SIZE *ovector = pcre2_get_ovector_pointer(md);
			int i;
			int ecount = nsp-1;
			if (ecount > mcount) ecount = mcount;
			for (i = 0;  i < ecount*2; )
			{
				if (ovector[i] == PCRE2_UNSET || ovector[i+1] == PCRE2_UNSET)
				{
					*sp++ = *ep++ = line;
					i += 2;
				} else
				{
					*sp++ = line + ovector[i++];
					*ep++ = line + ovector[i++];
				}
			}
		}
		pcre2_match_data_free(md);
	}
#endif
#if HAVE_RE_COMP
	matched = (re_exec(line + line_off) == 1);
	/*
	 * re_exec doesn't seem to provide a way to get the matched string.
	 */
#endif
#if HAVE_REGCMP
	matched = ((*ep++ = regex(pattern, line + line_off)) != NULL);
	if (matched)
		*sp++ = __loc1;
#endif
#if HAVE_V8_REGCOMP
#if HAVE_REGEXEC2
	matched = regexec2(pattern, line + line_off, notbol);
#else
	matched = regexec(pattern, line + line_off);
#endif
	if (matched)
	{
		*sp++ = pattern->startp[0];
		*ep++ = pattern->endp[0];
	}
#endif
	}
	*sp = *ep = NULL;
	return (matched != 0);
}

/*
 * Return TRUE if the match satisfies all conditions in *subsearch.
 * Update *subsearch to remove any satisfied conditions.
 */
static lbool subsearch_ok(constant char **sp, constant char **ep, int *subsearch)
{
	int i;
	if (*subsearch == 0)
		return TRUE;
	/* sp/ep are terminated by a NULL entry; entries after it are not set. */
	for (i = 1;  i <= NUM_SEARCH_COLORS && sp[i] != NULL && ep[i] != NULL;  i++)
	{
		if (ep[i] != sp[i]) /* i-th subpattern matched */
		{
			*subsearch &= ~SRCH_SUBSEARCH(i);
			if (*subsearch == 0)
				return TRUE;
		}
	}
	return FALSE;
}

/*
 * Like match_pattern1, but also handle SRCH_SUBSEARCH and SRCH_NO_MATCH.
 */
public lbool match_pattern(PATTERN_TYPE pattern, constant char *tpattern, constant char *line, size_t line_len, size_t line_off, constant char **sp, constant char **ep, int nsp, int notbol, int noteol, uintmax *work_left, int search_type)
{
	int subsearch = search_type & SRCH_SUBSEARCH_ALL;
	lbool matched;
	for (;;)
	{
		size_t mend;
		matched = match_pattern1(pattern, tpattern, line, line_len, line_off, sp, ep, nsp, notbol, noteol, work_left, search_type);
		if (!matched || subsearch_ok(sp, ep, &subsearch))
			break;
		/* We have a match, but it does not satisfy all SUBSEARCH conditions.
		 * Continue searching after this match. */
		mend = ptr_diff(ep[0], line);
		if (mend <= line_off)
		{
			/* If the match is empty, we can't progress. */
			matched = FALSE;
			break;
		}
		line_off = mend;
		notbol = 1;
	}
	/* A match that was stopped says nothing about the line, not even that it doesn't match. */
	if (ABORT_SIGS() || (work_left != NULL && *work_left == 0))
	{
		return (FALSE);
	}
	if (search_type & SRCH_NO_MATCH)
		matched = !matched;
	return matched;
}

/*
 * Return the name of the pattern matching library.
 */
public constant char * pattern_lib_name(void)
{
#if HAVE_GNU_REGEX
	return ("GNU");
#else
#if HAVE_POSIX_REGCOMP
	return ("POSIX");
#else
#if HAVE_PCRE2
	return ("PCRE2");
#else
#if HAVE_PCRE
	return ("PCRE");
#else
#if HAVE_RE_COMP
	return ("BSD");
#else
#if HAVE_REGCMP
	return ("V8");
#else
#if HAVE_V8_REGCOMP
	return ("Spencer V8");
#else
	return ("no");
#endif
#endif
#endif
#endif
#endif
#endif
#endif
}
