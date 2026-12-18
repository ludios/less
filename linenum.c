/*
 * Copyright (C) 1984-2026  Mark Nudelman
 *
 * You may distribute under the terms of either the GNU General Public
 * License or the Less License, as specified in the README file.
 *
 * For more information, see the README file.
 */


/*
 * Code to handle displaying line numbers.
 *
 * Finding the line number of a given file position is rather tricky.
 * We don't want to just start at the beginning of the file and
 * count newlines, because that is slow for large files (and also
 * wouldn't work if we couldn't get to the start of the file; e.g.
 * if input is a long pipe).
 *
 * So we use the function add_lnum to cache line numbers.
 * We try to be very clever and keep only the more interesting
 * line numbers when we run out of space in our table.  A line
 * number is more interesting than another when it is far from
 * other line numbers.   For example, we'd rather keep lines
 * 100,200,300 than 100,101,300.  200 is more interesting than
 * 101 because 101 can be derived very cheaply from 100, while
 * 200 is more expensive to derive from 100.
 *
 * The function currline() returns the line number of a given
 * position in the file.  As a side effect, it calls add_lnum
 * to cache the line number.  Therefore currline is occasionally
 * called to make sure we cache line numbers often enough.
 */

#include "less.h"
#if MSDOS_COMPILER==WIN32C
#include <windows.h>
#endif

/*
 * Structure to keep track of a line number and the associated file position.
 * A doubly-linked circular list of line numbers is kept ordered by line number.
 */
struct linenum_info
{
	struct linenum_info *next;      /* Link to next in the list */
	struct linenum_info *prev;      /* Line to previous in the list */
	POSITION pos;                   /* File position */
	POSITION gap;                   /* Gap between prev and next */
	LINENUM line;                   /* Line number */
};
/*
 * "gap" needs some explanation: the gap of any particular line number
 * is the distance between the previous one and the next one in the list.
 * ("Distance" means difference in file position.)  In other words, the
 * gap of a line number is the gap which would be introduced if this
 * line number were deleted.  It is used to decide which one to replace
 * when we have a new one to insert and the table is full.
 */

#define LONGTIME        (2)             /* In seconds */

static struct linenum_info anchor;      /* Anchor of the list */
static struct linenum_info *freelist;   /* Anchor of the unused entries */
static struct linenum_info pool[LINENUM_POOL]; /* The pool itself */
static struct linenum_info *spare;      /* We always keep one spare entry */
public lbool scanning_eof = FALSE;

/*
 * The end of the file and its line number (one more than the last
 * line's, if that line doesn't end with a newline), which -M's prompt
 * asks for every time.  add_lnum won't cache the end of a last line
 * that doesn't end with a newline (if the file grew, it would be the
 * middle of that line), so it's kept here, and used only while the
 * file is still eof_pos long.
 */
static POSITION eof_pos = NULL_POSITION;
static LINENUM eof_linenum;

extern int linenums;
extern int sigs;
extern int sc_height;
extern int header_lines;
extern int nonum_headers;
extern int time_want_filesize;
extern POSITION header_start_pos;

/*
 * Initialize the line number structures.
 */
public void clr_linenum(void)
{
	struct linenum_info *p;

	/*
	 * Put all the entries on the free list.
	 * Leave one for the "spare".
	 */
	for (p = pool;  p < &pool[LINENUM_POOL-2];  p++)
		p->next = p+1;
	pool[LINENUM_POOL-2].next = NULL;
	freelist = pool;

	spare = &pool[LINENUM_POOL-1];

	/*
	 * Initialize the anchor.
	 */
	anchor.next = anchor.prev = &anchor;
	anchor.gap = 0;
	anchor.pos = (POSITION)0;
	anchor.line = 1;

	eof_pos = NULL_POSITION;
}

/*
 * Calculate the gap for an entry.
 */
static void calcgap(struct linenum_info *p)
{
	/*
	 * Don't bother to compute a gap for the anchor.
	 * Also don't compute a gap for the last one in the list.
	 * The gap for that last one should be considered infinite,
	 * but we never look at it anyway.
	 */
	if (p == &anchor || p->next == &anchor)
		return;
	p->gap = p->next->pos - p->prev->pos;
}

/*
 * Add a new line number to the cache.
 * The specified position (pos) should be the file position of the
 * FIRST character in the specified line.
 */
public void add_lnum(LINENUM linenum, POSITION pos)
{
	struct linenum_info *p;
	struct linenum_info *new;
	struct linenum_info *nextp;
	struct linenum_info *prevp;
	POSITION mingap;

	/*
	 * Don't cache a position that is not the start of a line.
	 * In particular, the end of an unterminated last line
	 * would become the middle of a line if the file grows.
	 */
	if (pos > ch_zero() && (ch_seek(pos-1) || ch_forw_get() != '\n'))
	{
		if (pos == ch_length())
		{
			eof_pos = pos;
			eof_linenum = linenum;
		}
		return;
	}

	/*
	 * Find the proper place in the list for the new one.
	 * The entries are sorted by position.
	 */
	for (p = anchor.next;  p != &anchor && p->pos < pos;  p = p->next)
		if (p->line == linenum)
			/* We already have this one. */
			return;
	nextp = p;
	prevp = p->prev;

	if (freelist != NULL)
	{
		/*
		 * We still have free (unused) entries.
		 * Use one of them.
		 */
		new = freelist;
		freelist = freelist->next;
	} else
	{
		/*
		 * No free entries.
		 * Use the "spare" entry.
		 */
		new = spare;
		spare = NULL;
	}

	/*
	 * Fill in the fields of the new entry,
	 * and insert it into the proper place in the list.
	 */
	new->next = nextp;
	new->prev = prevp;
	new->pos = pos;
	new->line = linenum;

	nextp->prev = new;
	prevp->next = new;

	/*
	 * Recalculate gaps for the new entry and the neighboring entries.
	 */
	calcgap(new);
	calcgap(nextp);
	calcgap(prevp);

	if (spare == NULL)
	{
		/*
		 * We have used the spare entry.
		 * Scan the list to find the one with the smallest
		 * gap, take it out and make it the spare.
		 * We should never remove the last one, so stop when
		 * we get to p->next == &anchor.  This also avoids
		 * looking at the gap of the last one, which is
		 * not computed by calcgap.
		 */
		mingap = anchor.next->gap;
		for (p = anchor.next;  p->next != &anchor;  p = p->next)
		{
			if (p->gap <= mingap)
			{
				spare = p;
				mingap = p->gap;
			}
		}
		spare->next->prev = spare->prev;
		spare->prev->next = spare->next;
	}
}

typedef enum dm_type { DM_LINENUM, DM_POS, DM_SCAN_EOF } dm_type;
struct delayed_msg
{
	constant char *message;
	dm_type dmtype;
#if HAVE_TIME
	time_type startime;
#else
	int loopcount;
#endif
};

/*
 * If we spend a lot of time doing something, wait a little while,
 * then print a message telling the user that we're busy.
 */
static void start_delayed_msg(struct delayed_msg *dmsg, dm_type dmtype, constant char *message)
{
	dmsg->message = message;
	dmsg->dmtype = dmtype;
#if HAVE_TIME
	dmsg->startime = get_time();
#else
	dmsg->loopcount = 0;
#endif
}

static void delayed_msg(struct delayed_msg *dmsg)
{
	lbool print_msg = dmsg->message != NULL &&
#if HAVE_TIME
		get_time() >= dmsg->startime + LONGTIME;
#else
		++(dmsg->loopcount) > LONGLOOP;
#endif
	if (print_msg)
	{
		ierror(dmsg->message, NULL_PARG);
		dmsg->message = NULL; /* print message only once */
	}
}

static void abort_delayed_msg(struct delayed_msg *dmsg)
{
	if (dmsg->dmtype == DM_LINENUM && dmsg->message == NULL)
	{
		/*
		 * Turn off line numbers because the user has interrupted
		 * a lengthy line number calculation: one whose message
		 * has appeared.  An interrupt before that was probably
		 * meant for something else, such as a search.
		 */
		if (linenums == OPT_ONPLUS)
		{
			/* We were displaying line numbers, so need to repaint. */
			screen_trashed();
		}
		if (linenums != OPT_OFF)
		{
			linenums = OPT_OFF;
			error(LM(Line_numbers_turned_off), NULL_PARG);
		}
	}
}

/*
 * Besides once per line, advance the delayed message every this many
 * bytes, so that it appears (and an interrupt turns off line numbers)
 * even while scanning within a single very long line.
 */
#define SCAN_TICK       4096

#if MSDOS_COMPILER==WIN32C
/*
 * We don't have a timer signal on Windows, so scan_eof sets this deadline
 * (in GetTickCount64 terms) for --time-file-size, and scan_tick raises
 * S_TIMER once it has passed; 0 for none.  This is not as good as using
 * a signal because it doesn't interrupt a blocked read.
 * {{ Could probably do this with SetTimer and CancelSynchronousIo. }}
 */
static ULONGLONG scan_deadline = 0;
#endif

/*
 * Advance a scan's delayed message, and on Windows stop the scan
 * (as the timer signal does elsewhere) once scan_deadline has passed.
 */
static void scan_tick(struct delayed_msg *dmsg)
{
	delayed_msg(dmsg);
#if MSDOS_COMPILER==WIN32C
	if (scan_deadline != 0 && GetTickCount64() > scan_deadline)
	{
		sigs |= S_TIMER;
	}
#endif
}

/*
 * Note a line start found by forw_line_starts.
 *   pos:     the line start.
 *   n:       how many line starts were found before this one.
 *   p_first: as for forw_line_starts.
 *   p_last:  as for forw_line_starts.
 */
static void note_line_start(POSITION pos, LINENUM n, POSITION *p_first, POSITION *p_last)
{
	if (n == 0 && p_first != NULL)
	{
		*p_first = pos;
	}
	if (p_last != NULL)
	{
		*p_last = pos;
	}
}

/*
 * Scan forward for line starts, without storing the text.
 * A line starts after each newline, and at the end of the file
 * if the last line doesn't end with a newline.
 *   spos:    where to start reading; it's treated as a line start,
 *            so it's never counted as one.
 *   epos:    stop before reading the byte at epos;
 *            NULL_POSITION to read to the end of the file.
 *   maxn:    stop after finding this many line starts; 0 for no limit.
 *   dmsg:    delayed message to advance as we go, or NULL.
 *   p_first: if not NULL, set to the first line start found, if any.
 *   p_last:  if not NULL, set to the last line start found, if any.
 * Returns the number of line starts found in (spos, epos],
 * or -1 if interrupted (or stopped by the timer which scan_eof sets
 * for --time-file-size), or if the file ends (or can't be read) before epos.
 */
static LINENUM forw_line_starts(POSITION spos, POSITION epos, LINENUM maxn, struct delayed_msg *dmsg, POSITION *p_first, POSITION *p_last)
{
	POSITION len = ch_length();
	POSITION cpos;
	LINENUM n = 0;
	int c;
	int prev_c = '\n';

	if (ch_seek(spos))
	{
		return (-1);
	}
	for (cpos = spos;  epos == NULL_POSITION || cpos < epos;  cpos++)
	{
		c = ch_forw_get();
		if (c == EOI || ABORT_SIGS() || (sigs & S_TIMER))
		{
			break;
		}
		if (dmsg != NULL && (c == '\n' || (cpos + 1) % SCAN_TICK == 0))
		{
			scan_tick(dmsg);
		}
		if (c == '\n')
		{
			note_line_start(cpos + 1, n++, p_first, p_last);
			if (n == maxn)
			{
				return (n);
			}
		}
		prev_c = c;
	}
	if (ABORT_SIGS() || (sigs & S_TIMER) || (epos != NULL_POSITION && cpos < epos))
	{
		return (-1);
	}
	if (prev_c != '\n' && (epos == NULL_POSITION || epos == len))
	{
		/* We're at the end of the file, which ends the last line. */
		note_line_start(cpos, n++, p_first, p_last);
	}
	return (n);
}

/*
 * Are we using line numbers in the current file?
 * In a block device, only if -N shows them: it's seldom text,
 * and it's often so big that counting its lines to the end,
 * as -M's prompt does, would take very long.
 */
public lbool using_linenums(void)
{
	if (ch_getflags() & CH_BLOCKDEV)
	{
		return (linenums == OPT_ONPLUS);
	}
	return (linenums != OPT_OFF);
}

/*
 * Find the line number associated with a given position.
 * Return 0 if we can't figure it out.
 */
public LINENUM find_linenum(POSITION pos)
{
	struct linenum_info *p;
	LINENUM linenum;
	LINENUM n;
	POSITION first = NULL_POSITION;
	POSITION last = NULL_POSITION;
	lbool forw;
	struct delayed_msg dmsg;

	if (!using_linenums())
	{
		/*
		 * We're not using line numbers.
		 */
		return (0);
	}
	if (pos == NULL_POSITION)
		/*
		 * Caller doesn't know what he's talking about.
		 */
		return (0);
	if (pos <= ch_zero())
		/*
		 * Beginning of file is always line number 1.
		 */
		return (1);
	if (pos == eof_pos && pos == ch_length())
	{
		return (eof_linenum);
	}

	/*
	 * Find the entry nearest to the position we want.
	 */
	for (p = anchor.next;  p != &anchor && p->pos < pos;  p = p->next)
		continue;
	if (p->pos == pos)
		/* Found it exactly. */
		return (p->line);
	if ((p != &anchor && p->prev->line + 1 == p->line) ||
	    (p == &anchor && pos < eof_pos && eof_pos == ch_length() && p->prev->line + 1 == eof_linenum))
	{
		/*
		 * The line starts on either side (the later one may be
		 * the end of the file) are consecutive lines, so pos is
		 * within the earlier one.  This saves rescanning
		 * a very long line for every position within it.
		 */
		return (p->prev->line);
	}

	/*
	 * This is the (possibly) time-consuming part.
	 * We count the line starts between the position we want
	 * and the nearer of the entries on either side of it.
	 * We read only the bytes in between, which matters when
	 * the position is within a very long line.
	 * Counting back from the next entry, we don't read the byte
	 * just before it: that entry is a line start in any case
	 * (even an EOF which doesn't follow a newline).
	 */
	start_delayed_msg(&dmsg, DM_LINENUM, LM(Calculating_line_numbers));
	forw = (p == &anchor || pos - p->prev->pos < p->pos - pos);
	if (forw)
	{
		n = forw_line_starts(p->prev->pos, pos, 0, &dmsg, NULL, &last);
	} else
	{
		n = forw_line_starts(pos, p->pos - 1, 0, &dmsg, &first, NULL);
	}
	if (ABORT_SIGS())
	{
		abort_delayed_msg(&dmsg);
		return (0);
	}
	if (n < 0)
	{
		return (0);
	}

	/*
	 * We might as well cache the line start nearest to pos.
	 */
	if (forw)
	{
		/* The last line start found is the start of pos's line. */
		linenum = p->prev->line + n;
		if (n > 0)
		{
			add_lnum(linenum, last);
		}
	} else
	{
		/* The first line start found is the start of the next line. */
		linenum = p->line - n - 1;
		if (n > 0)
		{
			add_lnum(linenum + 1, first);
		}
	}
	if (pos == ch_length())
	{
		eof_pos = pos;
		eof_linenum = linenum;
	}
	return (linenum);
}

/*
 * Scan back to the n-th line start before a given one,
 * without storing the text.
 *   epos: a line start.
 *   n:    how many line starts to go back; at least 1.
 *   dmsg: delayed message to advance as we go.
 * Returns that line start, or NULL_POSITION if interrupted,
 * or if we reach the start of the file (or data we can't read) first.
 */
static POSITION back_line_start(POSITION epos, LINENUM n, struct delayed_msg *dmsg)
{
	POSITION cpos;
	int c;

	/* Skip the newline which ends the previous line. */
	if (ch_seek(epos) || ch_back_get() == EOI)
	{
		return (NULL_POSITION);
	}
	for (;;)
	{
		c = ch_back_get();
		if (c == EOI || ABORT_SIGS())
		{
			return (NULL_POSITION);
		}
		cpos = ch_tell();
		if (c == '\n' && --n == 0)
		{
			return (cpos + 1);
		}
		if (cpos % SCAN_TICK == 0)
		{
			delayed_msg(dmsg);
		}
	}
}

/*
 * Find the position of a given line number.
 * Return NULL_POSITION if we can't figure it out.
 */
public POSITION find_pos(LINENUM linenum)
{
	struct linenum_info *p;
	POSITION cpos;
	LINENUM n;
	struct delayed_msg dmsg;

	if (linenum <= 1)
		/*
		 * Line number 1 is beginning of file.
		 */
		return (ch_zero());

	/*
	 * Find the entry nearest to the line number we want.
	 */
	for (p = anchor.next;  p != &anchor && p->line < linenum;  p = p->next)
		continue;
	if (p->line == linenum)
		/* Found it exactly. */
		return (p->pos);

	start_delayed_msg(&dmsg, DM_POS, LM(Calculating_line_numbers));
	if (p == &anchor || linenum - p->prev->line < p->line - linenum)
	{
		/*
		 * Go forward.
		 */
		p = p->prev;
		n = forw_line_starts(p->pos, NULL_POSITION, linenum - p->line, &dmsg, NULL, &cpos);
		if (n != linenum - p->line)
		{
			cpos = NULL_POSITION;
		}
	} else
	{
		/*
		 * Go backward.
		 */
		cpos = back_line_start(p->pos, p->line - linenum, &dmsg);
	}
	if (ABORT_SIGS())
	{
		abort_delayed_msg(&dmsg);
		return (NULL_POSITION);
	}
	if (cpos == NULL_POSITION)
	{
		return (NULL_POSITION);
	}
	/*
	 * We might as well cache it.
	 */
	add_lnum(linenum, cpos);
	return (cpos);
}

/*
 * Return the line number of the "current" line.
 * The argument "where" tells which line is to be considered
 * the "current" line (e.g. TOP, BOTTOM, MIDDLE, etc).
 */
public LINENUM currline(int where)
{
	POSITION pos;
	POSITION len;
	LINENUM linenum;

	pos = position(where);
	len = ch_length();
	while (pos == NULL_POSITION && where >= 0 && where+1 < sc_height)
		pos = position(++where);
	if (pos == NULL_POSITION)
		pos = len;
	linenum = find_linenum(pos);
	/*
	 * The end of the file starts the line after the last, so we want
	 * the one before it.  That leaves an empty file with 0 (no line),
	 * which, like a line number we don't know, shows as "?".
	 */
	if (pos == len && linenum > 0)
	{
		linenum--;
	}
	return (linenum);
}

/*
 * Scan entire file, counting line numbers.
 */
public void scan_eof(void)
{
	POSITION pos = ch_zero();
	LINENUM linenum = 1;
	LINENUM n;
	struct delayed_msg dmsg;

	/* Without line numbers, scanning would only find the size. */
	if (!using_linenums() && ch_length() != NULL_POSITION)
	{
		return;
	}
	if (ch_seek(0))
		return;
	/*
	 * scanning_eof prevents the "Waiting for data" message from 
	 * overwriting "Determining length of file".
	 */
	start_delayed_msg(&dmsg, DM_SCAN_EOF, LM(Determining_length_of_file));
	scanning_eof = TRUE;
	if (time_want_filesize > 0)
	{
#if MSDOS_COMPILER==WIN32C
		scan_deadline = GetTickCount64() + time_want_filesize;
#else
		set_mstimer(time_want_filesize);
#endif
	}
	for (;;)
	{
		/* For efficiency, only add one every 256 line numbers. */
		n = forw_line_starts(pos, NULL_POSITION, 256, &dmsg, NULL, &pos);
		if (ABORT_SIGS() || (sigs & S_TIMER))
		{
			abort_delayed_msg(&dmsg);
			break;
		}
		if (n < 256)
		{
			break;
		}
		linenum += n;
		add_lnum(linenum, pos);
	}
	if (time_want_filesize > 0)
	{
#if MSDOS_COMPILER==WIN32C
		scan_deadline = 0;
#else
		set_mstimer(0);
#endif
		sigs &= ~S_TIMER;
	}
	scanning_eof = FALSE;
}

/*
 * Return a line number adjusted for display
 * (handles the --no-number-headers option).
 */
public LINENUM vlinenum(LINENUM linenum)
{
	if (nonum_headers && header_lines > 0)
	{
		LINENUM header_start_line = find_linenum(header_start_pos);
		if (header_start_line != 0)
		{
			LINENUM header_end_line = header_start_line + header_lines; /* first line after header */
			linenum = (linenum < header_end_line) ? 0 : linenum - header_end_line + 1;
		}
	}
	return linenum;
}
