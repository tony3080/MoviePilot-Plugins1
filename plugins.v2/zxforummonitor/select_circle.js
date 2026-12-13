async ({circleName}) => {
    const deadline = Date.now() + 15000;
    while (Date.now() < deadline) {
        if (document.querySelector('#log_name, #log_pwd, .login_wx_wrap'))
            return {error: 'login'};
        const joined = window.forum_select_join;
        if (Array.isArray(joined) && window.ListId && window.circleInfo) {
            const circle = joined.find(item => String(item.name).trim() === circleName);
            if (!circle) return {error: 'circle'};
            const id = String(circle.id);
            const options = [];
            const collect = rows => {
                for (const row of rows || []) {
                    if (row.value) options.push(row);
                    if (row.options) collect(row.options);
                }
            };
            collect(window.outRendHotPage && window.outRendHotPage.options);
            document.querySelectorAll('#forun_select option').forEach(option =>
                options.push({value: option.value}));
            // The site keeps the original select inside an HTML comment.
            const walker = document.createTreeWalker(document, NodeFilter.SHOW_COMMENT);
            while (walker.nextNode()) {
                if (!walker.currentNode.data.includes('<select')) continue;
                const doc = new DOMParser().parseFromString(walker.currentNode.data, 'text/html');
                doc.querySelectorAll('option').forEach(option =>
                    options.push({value: option.value}));
            }
            const selected = options.find(option =>
                String(option.value).split('+')[0] === id
                && String(option.value).endsWith('+join'));
            if (!selected) return {error: 'circle'};
            localStorage.setItem('publish_forun_select', selected.value);
            const switching = String(window.ListId) !== id || String(window.circleInfo.id) !== id;
            if (switching) {
                if (typeof window.changeFn !== 'function') return {error: 'circle'};
                window.vue_select_id = selected.value;
                if (window.outRendHotPage) window.outRendHotPage.value = selected.value;
                window.changeFn(selected.value);
            }
            return {
                circleId: id, circleName,
                reload: false, switching,
            };
        }
        await new Promise(resolve => setTimeout(resolve, 300));
    }
    return {error: 'circle'};
}
